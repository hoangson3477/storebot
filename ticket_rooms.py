"""Persistent sales/warranty panels that create a channel BEFORE an order exists."""
import asyncio
import logging

import discord

from diagnostics import interaction_context
from store_db import StoreError
from store_tickets import ticket_overwrites

log = logging.getLogger(__name__)
LABELS = {"sales": "Mua hàng", "warranty": "Bảo hành"}


class RoomCloseControls(discord.ui.View):
    def __init__(self, manager):
        super().__init__(timeout=None)
        self.manager = manager

    @discord.ui.button(label="Đóng ticket", custom_id="manageandstore:room:close:v1")
    async def close(self, interaction, button):
        await self.manager.cog.tickets.controls.run(interaction, "close")


class SalesControls(RoomCloseControls):
    @discord.ui.button(label="Đặt hàng theo SKU", style=discord.ButtonStyle.green,
                       custom_id="manageandstore:room:buy:v1")
    async def buy(self, interaction, button):
        from store import BuyModal
        await interaction.response.send_modal(BuyModal(self.manager.cog))


class TicketPanel(discord.ui.View):
    def __init__(self, manager, kind):
        super().__init__(timeout=None)
        self.manager, self.kind = manager, kind
        button = discord.ui.Button(label=f"Tạo ticket {LABELS[kind].lower()}", style=discord.ButtonStyle.green,
                                   custom_id=f"manageandstore:room:{kind}:v1")
        button.callback = self.open
        self.add_item(button)

    async def open(self, interaction):
        interaction_context(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if not interaction.guild or interaction.user.bot:
                raise StoreError("Mở ticket bằng tài khoản thành viên trong server.")
            cfg = await asyncio.to_thread(self.manager.cog.db.ticket_panel, interaction.guild_id, self.kind)
            if not cfg or cfg["channel_id"] != interaction.channel_id or cfg["message_id"] != interaction.message.id:
                raise StoreError("Panel đã được thay đổi. Dùng panel mới nhất của server.")
            channel = await self.manager.open(interaction.guild, interaction.user, self.kind, cfg)
            await interaction.followup.send(f"Ticket của bạn: {channel.mention}", ephemeral=True)
        except StoreError as exc:
            log.warning("ticket.panel_rejected kind=%s reason=%s", self.kind, exc)
            await interaction.followup.send(str(exc), ephemeral=True)
        except discord.Forbidden:
            log.exception("ticket.panel_forbidden kind=%s", self.kind)
            await interaction.followup.send("Bot thiếu quyền tạo kênh ticket. Nhờ admin kiểm tra quyền tại category.", ephemeral=True)
        except Exception:
            log.exception("ticket.panel_failed kind=%s", self.kind)
            await interaction.followup.send(f"Chưa mở được ticket. Mã tra log: {interaction.id}. Thử bấm lại để lấy ticket đã có.", ephemeral=True)


class RoomManager:
    def __init__(self, cog):
        self.cog = cog
        self.lock = asyncio.Lock()
        self.panels = {kind: TicketPanel(self, kind) for kind in LABELS}
        self.close_controls = RoomCloseControls(self)

    async def category(self, guild, category_id):
        category = await guild.fetch_channel(category_id)
        settings = await asyncio.to_thread(self.cog.db.settings, guild.id)
        roles = await guild.fetch_roles()
        staff = discord.utils.get(roles, id=settings.get("staff_role_id"))
        if not isinstance(category, discord.CategoryChannel) or not staff or staff.is_default() or staff.managed:
            raise StoreError("Kiểm tra category ticket và role nhân viên trong /store configure.")
        me = await guild.fetch_member(self.cog.bot.user.id)
        perms = category.permissions_for(me)
        if not all((perms.manage_channels, perms.manage_roles, perms.view_channel,
                    perms.send_messages, perms.embed_links, perms.attach_files)):
            raise StoreError("Bot cần Manage Channels, Manage Roles, View Channel, Send Messages, Embed Links, Attach Files tại category ticket.")
        return category, staff, me

    async def publish(self, ctx, kind, channel=None, category=None):
        cfg = await asyncio.to_thread(self.cog.db.ticket_panel, ctx.guild.id, kind)
        channel_id = channel.id if channel else (cfg["channel_id"] if cfg else None)
        category_id = category.id if category else (cfg["category_id"] if cfg else None)
        if not channel_id or not category_id:
            raise StoreError("Lần đầu cần chọn channel (kênh đăng panel) và category (nơi tạo ticket).")
        target = await ctx.guild.fetch_channel(channel_id)
        if not isinstance(target, discord.TextChannel):
            raise StoreError("Panel cần đăng tại một kênh văn bản trong server.")
        _, _, me = await self.category(ctx.guild, category_id)
        perms = target.permissions_for(me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.read_message_history):
            raise StoreError("Bot cần View Channel, Send Messages, Embed Links, Read Message History tại kênh panel.")
        embed = discord.Embed(title=f"{LABELS[kind]} — mở ticket riêng", color=discord.Color.blurple(),
            description=("Bấm nút bên dưới để tạo **một kênh riêng** trao đổi với nhân viên.\n" +
                         ("Bạn có thể hỏi sản phẩm trước; chỉ khi đặt hàng bot mới tạo đơn và QR thanh toán."
                          if kind == "sales" else "Gửi mã đơn và mô tả vấn đề cần bảo hành trong ticket. Không cần đặt đơn mới.")))
        embed.set_footer(text="Mỗi người có tối đa một ticket đang mở cho mỗi loại.")
        # Re-running the command updates the saved panel, rather than posting duplicates.
        message = None
        if cfg and cfg["channel_id"] == channel_id and cfg["message_id"]:
            try:
                message = await target.fetch_message(cfg["message_id"])
            except discord.NotFound:
                pass
        if message:
            await message.edit(embed=embed, view=self.panels[kind])
        else:
            message = await target.send(embed=embed, view=self.panels[kind])
        await asyncio.to_thread(self.cog.db.save_ticket_panel, ctx.guild.id, ctx.author.id, kind,
                                channel_id, category_id, message.id)
        log.info("ticket.panel_published guild=%s kind=%s channel=%s message=%s category=%s",
                 ctx.guild.id, kind, channel_id, message.id, category_id)
        return target

    async def open(self, guild, buyer, kind, cfg):
        async with self.lock:
            existing = await asyncio.to_thread(self.cog.db.open_room, guild.id, buyer.id, kind)
            if existing:
                try:
                    channel = await guild.fetch_channel(existing["channel_id"])
                except discord.NotFound:
                    await asyncio.to_thread(self.cog.db.forget_missing_ticket, guild.id, existing["channel_id"])
                else:
                    await self.cog.tickets.check_private(channel, existing)
                    log.info("ticket.room_reused channel=%s buyer=%s kind=%s", channel.id, buyer.id, kind)
                    return channel
            category, staff, me = await self.category(guild, cfg["category_id"])
            member = await guild.fetch_member(buyer.id)
            channel = await guild.create_text_channel(
                f"{'mua' if kind == 'sales' else 'bao-hanh'}-{buyer.id}", category=category,
                overwrites=ticket_overwrites(guild, member, staff, me),
                topic=f"Store {kind} ticket | buyer {buyer.id}", reason=f"Customer opened {kind} ticket")
            try:
                await self.cog.tickets.check_private(channel, {"guild_id": guild.id, "buyer_id": buyer.id})
                guide = ("Bạn muốn mua sản phẩm nào? Trao đổi với nhân viên hoặc dùng `/store products` để xem hàng, "
                         "`/store buy` để tạo đơn và QR ngay trong ticket này."
                         if kind == "sales" else "Hãy gửi mã đơn, sản phẩm và mô tả lỗi cần bảo hành để nhân viên kiểm tra.")
                await channel.send(f"{member.mention} — **Ticket {LABELS[kind].lower()}**\n{guide}\n"
                                   "Nhân viên dùng nút Đóng ticket sau khi hỗ trợ xong. Lịch sử được giữ lại.",
                                   view=SalesControls(self) if kind == "sales" else self.close_controls,
                                   allowed_mentions=discord.AllowedMentions(users=[member], roles=False, everyone=False))
                await asyncio.to_thread(self.cog.db.register_room, guild.id, buyer.id, kind, channel.id)
            except Exception:
                log.exception("ticket.room_registration_failed channel=%s", channel.id)
                try:
                    await channel.delete(reason="Ticket registration failed")
                except discord.HTTPException:
                    log.exception("ticket.room_rollback_failed channel=%s", channel.id)
                raise
            log.info("ticket.room_opened guild=%s buyer=%s kind=%s channel=%s order_created=false",
                     guild.id, buyer.id, kind, channel.id)
            return channel
