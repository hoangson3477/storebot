"""Ticket order workflow: !order new/amount/claim/feedback/queue + persistent Queue & Feedback."""
import asyncio
import io
import logging
import re
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from diagnostics import begin_command, discord_command, interaction_context, unwrap_error
from manual_payment import BankDetails
from order_service import OrderService, parse_amount, slugify_channel_name
from store_db import StoreError

log = logging.getLogger(__name__)
ORDER_STATUS = {
    "open": "Mới tạo",
    "quoted": "Chờ thanh toán",
    "claimed": "Trong hàng đợi",
    "completed": "Hoàn thành",
    "cancelled": "Đã hủy",
}


def format_vnd(value: int | None) -> str:
    if value is None:
        return "Chưa báo giá"
    return f"{value:,}".replace(",", ".") + " đ"


def queue_embed(guild_name: str, items: list[dict[str, Any]]) -> discord.Embed:
    embed = discord.Embed(
        title=f"Hàng đợi xử lý đơn — {guild_name}",
        color=discord.Color.gold() if items else discord.Color.green(),
    )
    if not items:
        embed.description = "Hiện không có đơn nào đang chờ xử lý."
    else:
        lines = []
        for idx, item in enumerate(items[:20], start=1):
            lines.append(
                f"**#{idx}** · `{item['code']}` — **{item['title']}**\n"
                f"Khách: <@{item['buyer_id']}> · Nhận đơn: <@{item['claimed_by']}> · "
                f"Giá: {format_vnd(item.get('amount'))} · <t:{item['claimed_at']}:R>"
            )
        if len(items) > 20:
            lines.append(f"… và {len(items) - 20} đơn khác.")
        embed.description = "\n\n".join(lines)[:4096]
    embed.set_footer(text=f"Tổng đơn đang xử lý: {len(items)} · Cập nhật tự động khi nhân viên claim/xong đơn")
    return embed


class FeedbackModal(discord.ui.Modal, title="Đánh giá đơn hàng"):
    rating: discord.ui.TextInput["FeedbackModal"] = discord.ui.TextInput(
        label="Số sao (1 đến 5)",
        default="5",
        min_length=1,
        max_length=1,
        placeholder="5",
    )
    comment: discord.ui.TextInput["FeedbackModal"] = discord.ui.TextInput(
        label="Nhận xét của bạn",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=800,
        placeholder="Nhận xét về tốc độ giao hàng, uy tín của shop...",
    )

    def __init__(self, cog: "OrderWorkflow", code: str, message: discord.Message | None):
        super().__init__(timeout=300)
        self.cog = cog
        self.code = code
        self.message = message

    async def on_submit(self, interaction: discord.Interaction):
        interaction_context(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if not interaction.guild or not interaction.guild_id:
                raise StoreError("Hãy đánh giá trong server.")
            try:
                stars = int((self.rating.value or "").strip())
            except ValueError as exc:
                raise StoreError("Số sao phải là số nguyên từ 1 đến 5.") from exc
            order = await asyncio.to_thread(
                self.cog.service.submit_feedback,
                interaction.guild_id,
                self.code,
                interaction.user.id,
                stars,
                self.comment.value or "",
            )
            cfg = await asyncio.to_thread(self.cog.service.config, interaction.guild_id)
            posted_channel_id = None
            if cfg.get("feedback_channel_id"):
                try:
                    channel = await interaction.guild.fetch_channel(cfg["feedback_channel_id"])
                    if isinstance(channel, discord.TextChannel):
                        vouch = discord.Embed(
                            title=f"{'⭐' * stars} ({stars}/5) — Feedback đơn #{order['code']}",
                            description=order.get("feedback_comment") or "Khách hài lòng với giao dịch.",
                            color=discord.Color.green(),
                        )
                        vouch.add_field(name="Sản phẩm / Dịch vụ", value=order["title"], inline=False)
                        vouch.add_field(name="Khách hàng", value=f"<@{order['buyer_id']}>", inline=True)
                        vouch.add_field(name="Người bán", value=f"<@{order.get('claimed_by') or order['seller_id']}>", inline=True)
                        if order.get("amount"):
                            vouch.add_field(name="Giá trị", value=format_vnd(order["amount"]), inline=True)
                        vouch.set_footer(text=f"Mã đơn {order['code']}")
                        await channel.send(
                            embed=vouch,
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                        posted_channel_id = channel.id
                except (discord.HTTPException, discord.NotFound):
                    log.exception("order.feedback_post_failed code=%s", order["code"])
            if self.message is not None:
                try:
                    disabled_view = discord.ui.View(timeout=None)
                    disabled_view.add_item(discord.ui.Button(
                        label="Đã gửi đánh giá ✓",
                        style=discord.ButtonStyle.secondary,
                        disabled=True,
                    ))
                    await self.message.edit(view=disabled_view)
                except discord.HTTPException:
                    pass
            reply = "Cảm ơn bạn đã đánh giá đơn hàng!"
            if posted_channel_id:
                reply += f" Đánh giá của bạn đã được đăng tại <#{posted_channel_id}>."
            await interaction.followup.send(reply, ephemeral=True)
            log.info("order.feedback_submitted code=%s stars=%s", order["code"], stars)
        except StoreError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except Exception:
            log.exception("order.feedback_failed code=%s", self.code)
            await interaction.followup.send(f"Chưa gửi được đánh giá. Mã tra log: {interaction.id}.", ephemeral=True)


class FeedbackButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"manageandstore:feedback:(?P<code>[A-Z0-9]{6})",
):
    def __init__(self, code: str):
        self.code = code
        super().__init__(
            discord.ui.Button(
                label="Đánh giá đơn hàng ⭐",
                style=discord.ButtonStyle.green,
                custom_id=f"manageandstore:feedback:{code}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str]):
        return cls(match["code"])

    async def callback(self, interaction: discord.Interaction):
        interaction_context(interaction)
        try:
            cog = interaction.client.get_cog("OrderWorkflow")  # type: ignore[attr-defined]
            if not isinstance(cog, OrderWorkflow) or not interaction.guild_id:
                raise StoreError("Tính năng đánh giá chưa sẵn sàng.")
            order = await asyncio.to_thread(cog.service.get_order, interaction.guild_id, self.code)
            if interaction.user.id != order["buyer_id"]:
                raise StoreError("Chỉ khách mua đơn này mới được bấm đánh giá.")
            if order["feedback_at"] is not None:
                raise StoreError("Bạn đã đánh giá đơn hàng này rồi.")
            await interaction.response.send_modal(FeedbackModal(cog, order["code"], interaction.message))
        except StoreError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
        except Exception:
            log.exception("order.feedback_button_failed code=%s", self.code)
            if not interaction.response.is_done():
                await interaction.response.send_message("Không mở được form đánh giá.", ephemeral=True)


class OrderWorkflow(commands.Cog):
    def __init__(self, bot: commands.Bot, store: Any, service: OrderService):
        self.bot = bot
        self.store = store
        self.service = service
        self.queue_lock = asyncio.Lock()

    async def cog_load(self):
        self.bot.add_dynamic_items(FeedbackButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(FeedbackButton)

    async def refresh_queue(self, guild: discord.Guild) -> discord.Message | None:
        async with self.queue_lock:
            cfg = await asyncio.to_thread(self.service.config, guild.id)
            channel_id = cfg.get("queue_channel_id")
            if not channel_id:
                return None
            try:
                channel = await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden):
                log.warning("order.queue_channel_unavailable guild=%s channel=%s", guild.id, channel_id)
                return None
            if not isinstance(channel, discord.TextChannel):
                return None
            items = await asyncio.to_thread(self.service.queue, guild.id)
            embed = queue_embed(guild.name, items)
            message_id = cfg.get("queue_message_id")
            if message_id:
                try:
                    msg = await channel.fetch_message(message_id)
                    await msg.edit(embed=embed)
                    return msg
                except discord.NotFound:
                    pass
                except discord.Forbidden:
                    log.warning("order.queue_edit_forbidden guild=%s channel=%s", guild.id, channel_id)
                    return None
            msg = await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            await asyncio.to_thread(self.service.set_queue_message, guild.id, channel.id, msg.id)
            return msg

    @commands.command(name="order")
    @commands.guild_only()
    async def order_command(self, ctx: commands.Context[Any], *, args: str = ""):
        begin_command(ctx)
        assert ctx.guild is not None
        tokens = args.strip().split()
        if not tokens or tokens[0].lower() == "help":
            return await ctx.send(
                "**Lệnh đơn hàng trong ticket:**\n"
                "`!order new <tên đơn>` — Tạo đơn mới & đổi tên kênh ticket\n"
                "`!order <mã> <giá>` — Tạo mã QR chuyển khoản (VD: `45k`, `1.5m`, `50000`)\n"
                "`!order <mã> claim` — Xác nhận đã nhận tiền & đưa vào hàng đợi (Queue)\n"
                "`!order <mã> feedback` — Hoàn tất đơn & gửi nút đánh giá cho khách\n"
                "`!order <mã> cancel` — Hủy đơn\n"
                "`!order queue` — Xem hàng đợi hiện tại"
            )

        sub = tokens[0].lower()
        if sub == "queue":
            items = await asyncio.to_thread(self.service.queue, ctx.guild.id)
            if await self.store.staff(ctx.guild, ctx.author.id):
                await self.refresh_queue(ctx.guild)
            return await ctx.send(embed=queue_embed(ctx.guild.name, items), allowed_mentions=discord.AllowedMentions.none())

        if not await self.store.staff(ctx.guild, ctx.author.id):
            raise StoreError("Chỉ nhân viên hoặc admin được dùng lệnh này.")

        if sub == "new":
            title = args.strip()[len(tokens[0]):].strip()
            if not title:
                raise StoreError("Nhập tên đơn. Ví dụ: `!order new nicho 3m`.")
            ticket = await asyncio.to_thread(self.store.db.ticket, ctx.guild.id, channel=ctx.channel.id)
            if not ticket or ticket["closed"]:
                raise StoreError("Hãy chạy `!order new <tên đơn>` bên trong kênh ticket đang mở.")
            order = await asyncio.to_thread(
                self.service.create_order,
                ctx.guild.id,
                ctx.channel.id,
                ticket["buyer_id"],
                ctx.author.id,
                title,
            )
            new_name = slugify_channel_name(title)
            renamed = False
            if isinstance(ctx.channel, discord.TextChannel) and ctx.channel.name != new_name:
                try:
                    await ctx.channel.edit(name=new_name, reason=f"Order {order['code']} created by {ctx.author.id}")
                    renamed = True
                except discord.HTTPException as exc:
                    log.warning("order.rename_failed channel=%s reason=%s", ctx.channel.id, exc)
            embed = discord.Embed(
                title=f"Đơn mới #{order['code']}",
                description=f"**{order['title']}**",
                color=discord.Color.blurple(),
            )
            embed.add_field(name="Mã đơn", value=f"`{order['code']}`", inline=True)
            embed.add_field(name="Khách hàng", value=f"<@{order['buyer_id']}>", inline=True)
            embed.add_field(name="Người tạo", value=f"<@{order['seller_id']}>", inline=True)
            embed.set_footer(text=f"Bước tiếp: !order {order['code']} 45k để tạo QR thanh toán")
            note = f"Đã đổi tên ticket thành `#{new_name}`." if renamed else ""
            log.info("order.created code=%s channel=%s", order["code"], ctx.channel.id)
            return await ctx.send(content=note or None, embed=embed, allowed_mentions=discord.AllowedMentions.none())

        code = tokens[0].upper()
        if len(tokens) == 1:
            order = await asyncio.to_thread(self.service.get_order, ctx.guild.id, code)
            embed = discord.Embed(title=f"Đơn #{order['code']}", description=order["title"], color=discord.Color.blue())
            embed.add_field(name="Trạng thái", value=ORDER_STATUS.get(order["status"], order["status"]), inline=True)
            embed.add_field(name="Số tiền", value=format_vnd(order.get("amount")), inline=True)
            embed.add_field(name="Khách", value=f"<@{order['buyer_id']}>", inline=True)
            if order.get("claimed_by"):
                embed.add_field(name="Nhận đơn", value=f"<@{order['claimed_by']}>", inline=True)
            return await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

        arg = tokens[1].lower()
        if arg == "claim":
            order = await asyncio.to_thread(self.service.claim_order, ctx.guild.id, code, ctx.author.id)
            await self.refresh_queue(ctx.guild)
            items = await asyncio.to_thread(self.service.queue, ctx.guild.id)
            pos = next((i for i, item in enumerate(items, start=1) if item["code"] == order["code"]), len(items))
            cfg = await asyncio.to_thread(self.service.config, ctx.guild.id)
            queue_hint = f" · Xem tại <#{cfg['queue_channel_id']}>" if cfg.get("queue_channel_id") else ""
            embed = queue_embed(ctx.guild.name, items)
            log.info("order.claimed code=%s actor=%s pos=%s", order["code"], ctx.author.id, pos)
            return await ctx.send(
                content=f"Đã claim đơn `{order['code']}` (**{order['title']}**) — vị trí **#{pos}** trong hàng đợi{queue_hint}.",
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )

        if arg == "feedback":
            order = await asyncio.to_thread(self.service.mark_feedback_ready, ctx.guild.id, code, ctx.author.id)
            await self.refresh_queue(ctx.guild)
            view = discord.ui.View(timeout=None)
            view.add_item(FeedbackButton(order["code"]))
            embed = discord.Embed(
                title=f"Đơn #{order['code']} đã hoàn tất!",
                description=(
                    f"Cảm ơn <@{order['buyer_id']}> đã mua **{order['title']}**.\n"
                    "Bấm nút bên dưới để gửi đánh giá về trải nghiệm giao dịch của bạn nhé!"
                ),
                color=discord.Color.green(),
            )
            log.info("order.feedback_requested code=%s actor=%s", order["code"], ctx.author.id)
            return await ctx.send(
                content=f"<@{order['buyer_id']}>",
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=order["buyer_id"])]),
            )

        if arg == "cancel":
            order = await asyncio.to_thread(self.service.cancel_order, ctx.guild.id, code, ctx.author.id)
            await self.refresh_queue(ctx.guild)
            log.info("order.cancelled code=%s actor=%s", order["code"], ctx.author.id)
            return await ctx.send(f"Đã hủy đơn `{order['code']}` (**{order['title']}**).")

        amount = parse_amount(tokens[1])
        order = await asyncio.to_thread(self.service.set_amount, ctx.guild.id, code, ctx.author.id, amount)
        try:
            bank = BankDetails.from_env()
            payload = bank.qr_payload(amount, order["code"])
        except ValueError as exc:
            raise StoreError(str(exc)) from exc
        import qrcode

        image = qrcode.make(payload)
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        stream.seek(0)
        file = discord.File(stream, filename="payment-qr.png")
        embed = discord.Embed(
            title=f"QR Thanh toán — Đơn #{order['code']}",
            description=f"**{order['title']}**",
            color=discord.Color.blue(),
        )
        embed.add_field(name="Số tiền", value=format_vnd(amount), inline=True)
        embed.add_field(name="Nội dung CK", value=f"`{order['code']}`", inline=True)
        embed.add_field(name="Người nhận", value=f"{bank.name} — `{bank.account}`", inline=False)
        embed.set_image(url="attachment://payment-qr.png")
        embed.set_footer(text=f"Sau khi nhận tiền, nhân viên gõ: !order {order['code']} claim")
        log.info("order.qr_generated code=%s amount=%s", order["code"], amount)
        return await ctx.send(
            content=f"<@{order['buyer_id']}> quét mã QR bên dưới (giữ đúng số tiền và nội dung `{order['code']}`).",
            embed=embed,
            file=file,
            allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=order["buyer_id"])]),
        )

    @discord_command(commands.hybrid_command(
        name="order_setup",
        description="Cấu hình kênh hàng đợi (Queue) và kênh đánh giá (Feedback)",
    ))
    @commands.guild_only()
    @commands.has_guild_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    async def order_setup_command(
        self,
        ctx: commands.Context[Any],
        queue_channel: discord.TextChannel,
        feedback_channel: discord.TextChannel,
    ):
        begin_command(ctx)
        assert ctx.guild is not None and self.bot.user is not None
        me = await ctx.guild.fetch_member(self.bot.user.id)
        for label, ch in (("Hàng đợi (Queue)", queue_channel), ("Đánh giá (Feedback)", feedback_channel)):
            perms = ch.permissions_for(me)
            if not (perms.view_channel and perms.send_messages and perms.embed_links):
                raise StoreError(f"Bot cần View Channel, Send Messages, Embed Links tại kênh {label} ({ch.mention}).")
        await asyncio.to_thread(
            self.service.set_channels,
            ctx.guild.id,
            ctx.author.id,
            queue_channel.id,
            feedback_channel.id,
        )
        await self.refresh_queue(ctx.guild)
        log.info("order.setup_saved guild=%s queue=%s feedback=%s", ctx.guild.id, queue_channel.id, feedback_channel.id)
        await ctx.send(
            f"Đã lưu cấu hình:\n- Kênh Queue: {queue_channel.mention}\n- Kênh Feedback: {feedback_channel.mention}",
            ephemeral=True,
        )

    async def _reply_error(self, ctx: commands.Context[Any], error: Exception):
        begin_command(ctx)
        original = unwrap_error(error)
        if isinstance(original, StoreError):
            message = str(original)
        elif isinstance(original, commands.NoPrivateMessage):
            message = "Dùng lệnh này trong server."
        elif isinstance(original, commands.MissingPermissions):
            message = "Bạn cần quyền Administrator để cấu hình."
        elif isinstance(original, commands.MissingRequiredArgument):
            message = "Thiếu tham số. Gõ `!order` để xem hướng dẫn."
        else:
            log.error("order.command_failed", exc_info=(type(original), original, original.__traceback__))
            ref = getattr(ctx, "log_reference", "unknown")
            message = f"Có lỗi xử lý lệnh đơn hàng. Mã tra log: {ref}."
        await ctx.send(message, ephemeral=True)

    @order_command.error
    async def on_order_error(self, ctx: commands.Context[Any], error: Exception):
        await self._reply_error(ctx, error)

    @order_setup_command.error
    async def on_order_setup_error(self, ctx: commands.Context[Any], error: Exception):
        await self._reply_error(ctx, error)


async def setup(bot: commands.Bot):
    store: Any = bot.get_cog("Store")
    if not store:
        raise RuntimeError("Load store before order_workflow")
    service = OrderService(store.db)
    await asyncio.to_thread(service.initialize)
    await bot.add_cog(OrderWorkflow(bot, store, service))
