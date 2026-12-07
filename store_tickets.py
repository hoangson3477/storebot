"""Private, persistent order tickets backed by the existing store orders."""
import asyncio
import io
import logging

import discord

from store_db import StoreError
from diagnostics import interaction_context
from transcript import collect_channel_messages, render_transcript_html

log = logging.getLogger(__name__)


def ticket_overwrites(guild, buyer, staff, bot):
    return {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        buyer: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                           attach_files=True),
        staff: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                           attach_files=True),
        bot: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                         manage_channels=True, manage_roles=True, embed_links=True, attach_files=True),
    }


def ticket_private(channel, buyer_id, staff_id, bot_id):
    # Include explicit member overrides, and roles granted visibility after ticket creation.
    for role in channel.guild.roles:
        if role.permissions.administrator or role.id == staff_id:
            continue
        if role.tags and role.tags.bot_id == bot_id:
            continue
        if channel.permissions_for(role).view_channel:
            return False
    for target, overwrite in channel.overwrites.items():
        if not isinstance(target, discord.Role) and overwrite.view_channel is True:
            if target.id in (buyer_id, bot_id):
                continue
            if not isinstance(target, discord.Member):
                return False
            if not target.guild_permissions.administrator and not any(r.id == staff_id for r in target.roles):
                return False
    return True


class TicketControls(discord.ui.View):
    def __init__(self, manager):
        super().__init__(timeout=None)
        self.manager = manager

    async def run(self, interaction, action):
        interaction_context(interaction)
        log.info("ticket.action_started action=%s", action)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            row = await self.manager.current(interaction)
            cog = self.manager.cog
            if action == "close":
                if not await cog.staff(interaction.guild, interaction.user.id):
                    raise StoreError("Chỉ nhân viên hoặc admin được đóng ticket.")
                await self.manager.close(interaction.guild, interaction.channel, interaction.user.id)
                try:
                    return await interaction.followup.send("Đã lưu transcript vào kênh log và xóa kênh ticket.", ephemeral=True)
                except discord.NotFound:
                    return None
            if row["order_code"] is None:
                raise StoreError("Ticket chưa có đơn thanh toán. Dùng /store buy trong ticket mua hàng; với bảo hành, gửi mã đơn cho nhân viên.")
            order = await asyncio.to_thread(cog.db.order, row["order_code"], interaction.guild_id)
            log.info("ticket.action_order action=%s order=%s status=%s", action, row["order_code"], order["status"])
            if action == "sent":
                if interaction.user.id != row["buyer_id"]:
                    raise StoreError("Chỉ khách mua đơn này được báo đã chuyển tiền.")
                if order["status"] != "pending" and not (order.get("provider") == "manual" and order["status"] == "review"):
                    raise StoreError("Đơn này không còn chờ thanh toán.")
                now = asyncio.get_running_loop().time()
                previous = self.manager.reminders.get(row["order_code"], -100)
                if now - previous < 60:
                    raise StoreError("Đã báo nhân viên. Vui lòng chờ ít nhất 60 giây trước khi báo lại.")
                if order.get("provider") == "manual":
                    await asyncio.to_thread(cog.db.report_transfer, order["code"], interaction.guild_id, interaction.user.id)
                self.manager.reminders[row["order_code"]] = now
                await interaction.channel.send(
                    "Khách báo đã chuyển tiền. Nhân viên kiểm tra giao dịch ngân hàng rồi dùng "
                    f"`/store paid code: {order.get('description') or order['code']}` nếu đúng tiền. "
                    "Thông báo này chưa xác nhận thanh toán.")
                log.info("ticket.transfer_reported order=%s verified=false", row["order_code"])
                return await interaction.followup.send("Đã báo trong ticket để nhân viên kiểm tra.", ephemeral=True)
            from store import payment_message
            await interaction.followup.send(**payment_message(order), ephemeral=True)
        except (StoreError, discord.Forbidden) as exc:
            log.warning("ticket.action_rejected action=%s error_type=%s reason=%s", action, type(exc).__name__, exc,
                        exc_info=isinstance(exc, discord.Forbidden))
            text = str(exc) if isinstance(exc, StoreError) else "Bot thiếu quyền thao tác trong ticket."
            await interaction.followup.send(text, ephemeral=True)
        except Exception:
            log.exception("ticket.action_failed action=%s", action)
            await interaction.followup.send(f"Có lỗi xử lý ticket. Mã tra log: {interaction.id}. Dùng /store order để kiểm tra đơn.", ephemeral=True)

    @discord.ui.button(label="Xem đơn / QR", custom_id="manageandstore:ticket:refresh:v1")
    async def refresh(self, interaction, button):
        await self.run(interaction, "refresh")

    @discord.ui.button(label="Tôi đã chuyển tiền", style=discord.ButtonStyle.green,
                       custom_id="manageandstore:ticket:sent:v1")
    async def sent(self, interaction, button):
        await self.run(interaction, "sent")

    @discord.ui.button(label="Đóng ticket", style=discord.ButtonStyle.secondary,
                       custom_id="manageandstore:ticket:close:v1")
    async def close(self, interaction, button):
        await self.run(interaction, "close")


class TicketManager:
    def __init__(self, cog):
        self.cog = cog
        self.lock = asyncio.Lock()
        self.controls = TicketControls(self)
        self.reminders = {}

    async def current(self, interaction):
        if not interaction.guild:
            raise StoreError("Dùng ticket trong server.")
        row = await asyncio.to_thread(self.cog.db.ticket, interaction.guild_id, channel=interaction.channel_id)
        if not row or row["closed"]:
            raise StoreError("Ticket không tồn tại hoặc đã đóng.")
        if interaction.user.id != row["buyer_id"] and not await self.cog.staff(interaction.guild, interaction.user.id):
            raise StoreError("Bạn không có quyền thao tác ticket này.")
        await self.check_private(interaction.channel, row)
        return row

    async def check_private(self, channel, row):
        settings = await asyncio.to_thread(self.cog.db.settings, row["guild_id"])
        if not ticket_private(channel, row["buyer_id"], settings.get("staff_role_id"), self.cog.bot.user.id):
            log.error("ticket.privacy_check_failed guild=%s channel=%s buyer=%s", row["guild_id"], channel.id, row["buyer_id"])
            raise StoreError("Quyền ticket đã thay đổi và không còn riêng tư. Nhờ admin kiểm tra quyền kênh.")

    async def open(self, guild, order):
        log.info("ticket.open_started guild=%s order=%s buyer=%s", guild.id, order["code"], order["buyer_id"])
        async with self.lock:
            existing = await asyncio.to_thread(self.cog.db.ticket, guild.id, code=order["code"])
            if existing:
                if existing["closed"]:
                    raise StoreError("Ticket của đơn đã đóng; bạn vẫn xem đơn bằng /store order.")
                try:
                    channel = await guild.fetch_channel(existing["channel_id"])
                except discord.NotFound:
                    log.warning("ticket.channel_missing order=%s channel=%s recreating=true", order["code"], existing["channel_id"])
                    await asyncio.to_thread(self.cog.db.forget_missing_ticket, guild.id, existing["channel_id"])
                else:
                    await self.check_private(channel, existing)
                    log.info("ticket.reused order=%s channel=%s", order["code"], channel.id)
                    return channel
            if order["status"] in ("completed", "cancelled", "expired"):
                raise StoreError("Không mở ticket mới cho đơn đã kết thúc.")
            room = await asyncio.to_thread(self.cog.db.open_room, guild.id, order["buyer_id"], "sales")
            if room and room["order_code"] is None:
                try:
                    channel = await guild.fetch_channel(room["channel_id"])
                except discord.NotFound:
                    await asyncio.to_thread(self.cog.db.forget_missing_ticket, guild.id, room["channel_id"])
                else:
                    await self.check_private(channel, room)
                    await asyncio.to_thread(self.cog.db.attach_room_order, guild.id, order["buyer_id"], channel.id, order["code"])
                    await self.welcome(channel, await guild.fetch_member(order["buyer_id"]), order)
                    return channel
            category_id = await asyncio.to_thread(self.cog.db.ticket_category, guild.id)
            settings = await asyncio.to_thread(self.cog.db.settings, guild.id)
            if not category_id:
                raise StoreError("Admin cần chạy /store ticketsetup trước.")
            category = await guild.fetch_channel(category_id)
            roles = await guild.fetch_roles()
            staff = discord.utils.get(roles, id=settings.get("staff_role_id"))
            if not isinstance(category, discord.CategoryChannel) or not staff or staff.is_default() or staff.managed:
                raise StoreError("Category hoặc role nhân viên không hợp lệ. Admin kiểm tra cấu hình store.")
            me = await guild.fetch_member(self.cog.bot.user.id)
            perms = category.permissions_for(me)
            if not all((perms.manage_channels, perms.manage_roles, perms.view_channel, perms.send_messages, perms.embed_links, perms.attach_files)):
                raise StoreError("Bot cần Manage Channels, Manage Roles, View Channel, Send Messages, Embed Links, Attach Files tại category.")
            buyer = await guild.fetch_member(order["buyer_id"])
            name = f"mua-{(order.get('description') or str(order['code'])).lower()}"
            channel = await guild.create_text_channel(name, category=category,
                overwrites=ticket_overwrites(guild, buyer, staff, me),
                topic=f"Store order {order['code']} | buyer {buyer.id}", reason=f"Purchase ticket {order['code']}")
            log.info("ticket.channel_created order=%s channel=%s category=%s", order["code"], channel.id, category.id)
            try:
                await self.check_private(channel, {"guild_id": guild.id, "buyer_id": buyer.id})
                await self.welcome(channel, buyer, order)
                await asyncio.to_thread(self.cog.db.bind_ticket, order["code"], guild.id, buyer.id, channel.id)
            except Exception:
                log.exception("ticket.registration_failed order=%s channel=%s rollback=true", order["code"], channel.id)
                try:
                    await channel.delete(reason="Could not register private store ticket")
                    log.warning("ticket.rollback_completed order=%s channel=%s", order["code"], channel.id)
                except discord.HTTPException:
                    log.exception("ticket.rollback_failed order=%s channel=%s manual_cleanup_required=true", order["code"], channel.id)
                raise
            log.info("ticket.open_completed order=%s channel=%s", order["code"], channel.id)
            return channel

    async def welcome(self, channel, buyer, order):
        from store import payment_message
        kwargs = payment_message(order)
        kwargs["view"] = self.controls
        await channel.send(
            f"{buyer.mention} — ticket mua hàng riêng của bạn. Trao đổi và gửi bằng chứng tại đây.\n"
            "Quét QR, giữ đúng số tiền/nội dung. Nút **Tôi đã chuyển tiền** chỉ báo nhân viên kiểm tra.\n"
            f"Nhân viên: `/store paid code: {order.get('description') or order['code']}` → "
            "`/store process` → giao hàng → `/store complete`. Đóng ticket sau khi xử lý xong.",
            **kwargs, allowed_mentions=discord.AllowedMentions(users=[buyer]))

    async def close(self, guild, channel, actor):
        log.info("ticket.close_started guild=%s channel=%s actor=%s", guild.id, channel.id, actor)
        async with self.lock:
            row = await asyncio.to_thread(self.cog.db.ticket, guild.id, channel=channel.id)
            if not row or row["closed"]:
                raise StoreError("Ticket không tồn tại hoặc đã đóng.")
            await self.check_private(channel, row)
            if row["order_code"] is not None:
                order = await asyncio.to_thread(self.cog.db.order, row["order_code"], guild.id)
                if order["status"] not in ("completed", "cancelled", "expired"):
                    raise StoreError("Hoàn thành hoặc hủy đơn trước khi đóng ticket; đóng ticket không hủy đơn.")
            settings = await asyncio.to_thread(self.cog.db.settings, guild.id)
            log_channel_id = settings.get("log_channel_id")
            if not log_channel_id:
                raise StoreError("Admin cần cấu hình kênh log (/store configure) trước khi đóng ticket.")
            log_channel = await guild.fetch_channel(log_channel_id)
            if not isinstance(log_channel, discord.TextChannel):
                raise StoreError("Kênh log không hợp lệ.")
            try:
                buyer = await guild.fetch_member(row["buyer_id"])
                buyer_label = f"{buyer.display_name} ({buyer.id})"
            except (discord.NotFound, AttributeError):
                buyer_label = f"User {row['buyer_id']}"
            try:
                closer = await guild.fetch_member(actor)
                closer_label = f"{closer.display_name} ({actor})"
            except (discord.NotFound, AttributeError):
                closer_label = f"User {actor}"
            messages = await collect_channel_messages(channel)
            html_bytes = render_transcript_html(guild.name, channel.name, buyer_label, closer_label, messages)
            summary = discord.Embed(
                title=f"Transcript ticket #{channel.name}",
                color=discord.Color.blurple(),
            )
            summary.add_field(name="Khách hàng", value=f"<@{row['buyer_id']}>", inline=True)
            summary.add_field(name="Đóng bởi", value=f"<@{actor}>", inline=True)
            summary.add_field(name="Số tin nhắn", value=str(len(messages)), inline=True)
            transcript_file = discord.File(io.BytesIO(html_bytes), filename=f"transcript-{channel.name}.html")
            await log_channel.send(embed=summary, file=transcript_file, allowed_mentions=discord.AllowedMentions.none())
            await asyncio.to_thread(self.cog.db.close_ticket, guild.id, channel.id, actor)
            log.info("ticket.closed order=%s channel=%s actor=%s messages=%s", row["order_code"], channel.id, actor, len(messages))
            await channel.delete(reason=f"Store ticket closed with transcript by {actor}")
