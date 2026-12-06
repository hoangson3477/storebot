"""Discord admin commands and join events for auto-role and welcome messages."""
import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from community_service import CommunityService, DEFAULT_WELCOME, render_welcome, validate_autorole, validate_template
from diagnostics import begin_command, context, discord_command, unwrap_error
from store_db import StoreError

log = logging.getLogger(__name__)


class Community(commands.Cog):
    def __init__(self, bot, service):
        self.bot, self.service = bot, service

    async def cog_check(self, ctx):
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        if not ctx.author.guild_permissions.administrator:
            raise commands.MissingPermissions(["administrator"])
        return True

    async def cog_before_invoke(self, ctx):
        if ctx.interaction:
            await ctx.defer(ephemeral=True)

    async def cog_command_error(self, ctx, error):
        begin_command(ctx)
        error = unwrap_error(error)
        if isinstance(error, StoreError):
            text = str(error)
            log.warning("community.command_rejected command=%s reason=%s", ctx.command, error)
        elif isinstance(error, commands.NoPrivateMessage):
            text = "Dùng lệnh cấu hình trong server."
        elif isinstance(error, commands.MissingPermissions):
            text = "Cần quyền Administrator để cấu hình auto-role và lời chào."
        elif isinstance(error, commands.UserInputError):
            text = "Tham số chưa hợp lệ. Dùng /help topic: community để xem ví dụ."
        elif isinstance(error, discord.Forbidden):
            text = "Bot thiếu quyền Discord. Kiểm tra Manage Roles/thứ tự role hoặc View Channel/Send Messages tại kênh chào."
            log.warning("community.discord_forbidden command=%s code=%s", ctx.command, error.code,
                        exc_info=(type(error), error, error.__traceback__))
        else:
            log.error("community.command_failed command=%s", ctx.command,
                      exc_info=(type(error), error, error.__traceback__))
            text = f"Có lỗi cấu hình. Mã tra log: {ctx.log_reference}."
        await ctx.send(text, ephemeral=True)

    @discord_command(commands.hybrid_group(name="autorole", description="Tự gán role cho thành viên mới", invoke_without_command=True))
    @commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def autorole(self, ctx):
        await self.show_roles(ctx)

    async def show_roles(self, ctx):
        settings = await asyncio.to_thread(self.service.settings, ctx.guild.id)
        lines = []
        for role_id in settings["auto_role_ids"]:
            role = ctx.guild.get_role(role_id)
            lines.append(f"{role.mention} (`{role_id}`)" if role else f"Role đã xóa: `{role_id}`")
        await ctx.send("**Auto-role khi thành viên vào server**\n" + ("\n".join(lines) or "Chưa cấu hình role.") +
                       "\nKhông áp dụng cho bot; thành viên chờ duyệt sẽ được gán sau khi hoàn tất duyệt.", ephemeral=True)

    @discord_command(autorole.command(name="list", description="Xem các role tự gán"))
    async def role_list(self, ctx):
        await self.show_roles(ctx)

    @discord_command(autorole.command(name="add", description="Thêm role tự gán; tối đa 10 role mỗi server"))
    async def role_add(self, ctx, role: discord.Role):
        me = ctx.guild.me or await ctx.guild.fetch_member(self.bot.user.id)
        validate_autorole(ctx.guild, role, me, ctx.author)
        changed = await asyncio.to_thread(self.service.add_role, ctx.guild.id, ctx.author.id, role.id)
        await ctx.send(f"{'Đã thêm' if changed else 'Đã có'} auto-role {role.mention}. Chỉ áp dụng cho thành viên vào sau cấu hình.", ephemeral=True)

    @discord_command(autorole.command(name="remove", description="Bỏ một auto-role khỏi cấu hình"))
    async def role_remove(self, ctx, role: discord.Role):
        changed = await asyncio.to_thread(self.service.remove_role, ctx.guild.id, ctx.author.id, role.id)
        await ctx.send("Đã bỏ auto-role khỏi cấu hình." if changed else "Role chưa có trong cấu hình.", ephemeral=True)

    @discord_command(autorole.command(name="clear", description="Tắt toàn bộ auto-role; không gỡ role của thành viên cũ"))
    async def role_clear(self, ctx):
        await asyncio.to_thread(self.service.clear_roles, ctx.guild.id, ctx.author.id)
        await ctx.send("Đã tắt toàn bộ auto-role cho thành viên mới.", ephemeral=True)

    @discord_command(commands.hybrid_group(name="welcome", description="Cấu hình lời chào thành viên mới", invoke_without_command=True))
    @commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def welcome(self, ctx):
        await self.show_welcome(ctx)

    async def show_welcome(self, ctx):
        cfg = await asyncio.to_thread(self.service.settings, ctx.guild.id)
        channel = f"<#{cfg['welcome_channel_id']}>" if cfg["welcome_channel_id"] else "Chưa chọn"
        embed = discord.Embed(title="Lời chào thành viên mới", color=discord.Color.blurple(),
                              description=cfg["welcome_message"])
        embed.add_field(name="Trạng thái", value="Bật" if cfg["welcome_enabled"] else "Tắt")
        embed.add_field(name="Kênh", value=channel)
        embed.set_footer(text="Biến: {member}, {username}, {server}, {count} • /welcome test để gửi thử")
        await ctx.send(embed=embed, ephemeral=True)

    @discord_command(welcome.command(name="status", description="Xem cấu hình lời chào"))
    async def welcome_status(self, ctx):
        await self.show_welcome(ctx)

    @discord_command(welcome.command(name="set", description="Chọn kênh và lời chào; tự bật gửi lời chào"))
    @app_commands.describe(message="Biến: {member}, {username}, {server}, {count}")
    async def welcome_set(self, ctx, channel: discord.TextChannel, *, message: str = DEFAULT_WELCOME):
        validate_template(message)
        await self.welcome_channel(ctx.guild, channel.id)
        await asyncio.to_thread(self.service.set_welcome, ctx.guild.id, ctx.author.id, channel.id, message)
        await ctx.send(f"Đã bật lời chào tại {channel.mention}. Dùng /welcome test để gửi thử.", ephemeral=True)

    @discord_command(welcome.command(name="disable", description="Tắt lời chào; giữ cấu hình đã lưu"))
    async def welcome_disable(self, ctx):
        await asyncio.to_thread(self.service.disable_welcome, ctx.guild.id, ctx.author.id)
        await ctx.send("Đã tắt lời chào.", ephemeral=True)

    @discord_command(welcome.command(name="test", description="Gửi lời chào thử vào kênh đã cấu hình"))
    async def welcome_test(self, ctx):
        cfg = await asyncio.to_thread(self.service.settings, ctx.guild.id)
        if not cfg["welcome_enabled"]:
            raise StoreError("Lời chào chưa bật. Chạy /welcome set trước.")
        await self.send_welcome(ctx.author, cfg)
        await ctx.send("Đã gửi lời chào thử vào kênh đã cấu hình.", ephemeral=True)

    async def welcome_channel(self, guild, channel_id):
        channel = await guild.fetch_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            raise StoreError("Kênh chào cần là kênh văn bản trong server.")
        me = guild.me or await guild.fetch_member(self.bot.user.id)
        perms = channel.permissions_for(me)
        if not (perms.view_channel and perms.send_messages):
            raise StoreError("Bot cần View Channel và Send Messages tại kênh chào.")
        return channel

    async def send_welcome(self, member, cfg):
        channel = await self.welcome_channel(member.guild, cfg["welcome_channel_id"])
        text = render_welcome(cfg["welcome_message"], member=member.mention, username=member.display_name,
                              server=member.guild.name, count=member.guild.member_count or 0)
        await channel.send(text, allowed_mentions=discord.AllowedMentions(
            everyone=False, roles=False, users=[member], replied_user=False))
        log.info("welcome.sent guild=%s user=%s channel=%s", member.guild.id, member.id, channel.id)

    async def apply_roles(self, member, role_ids):
        if member.pending:
            log.info("autorole.waiting_for_screening guild=%s user=%s", member.guild.id, member.id)
            return
        me = member.guild.me or await member.guild.fetch_member(self.bot.user.id)
        for role_id in role_ids:
            role = member.guild.get_role(role_id)
            if role is None:
                log.warning("autorole.role_missing guild=%s role=%s", member.guild.id, role_id)
                continue
            try:
                validate_autorole(member.guild, role, me)
                if any(existing.id == role_id for existing in member.roles):
                    continue
                await member.add_roles(role, reason="Configured auto-role for new member", atomic=True)
                log.info("autorole.assigned guild=%s user=%s role=%s", member.guild.id, member.id, role_id)
            except StoreError as exc:
                log.warning("autorole.rejected guild=%s user=%s role=%s reason=%s", member.guild.id, member.id, role_id, exc)
            except discord.HTTPException:
                log.exception("autorole.assignment_failed guild=%s user=%s role=%s", member.guild.id, member.id, role_id)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.bot:
            return
        token = context.set(f"event=member_join guild={member.guild.id} user={member.id}")
        try:
            log.info("community.member_joined")
            cfg = await asyncio.to_thread(self.service.settings, member.guild.id)
            try:
                await self.apply_roles(member, cfg["auto_role_ids"])
            except Exception:
                log.exception("autorole.join_failed")
            if cfg["welcome_enabled"]:
                try:
                    await self.send_welcome(member, cfg)
                except Exception:
                    log.exception("welcome.join_failed channel=%s", cfg["welcome_channel_id"])
        except Exception:
            log.exception("community.join_configuration_failed")
        finally:
            context.reset(token)

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if after.bot or not before.pending or after.pending:
            return
        token = context.set(f"event=screening_completed guild={after.guild.id} user={after.id}")
        try:
            cfg = await asyncio.to_thread(self.service.settings, after.guild.id)
            await self.apply_roles(after, cfg["auto_role_ids"])
        except Exception:
            log.exception("autorole.screening_failed")
        finally:
            context.reset(token)


async def setup(bot):
    store = bot.get_cog("Store")
    if store is None:
        raise RuntimeError("Load store before community to share the database adapter")
    service = CommunityService(store.db)
    await asyncio.to_thread(service.initialize)
    await bot.add_cog(Community(bot, service))
    log.info("community.loaded members_intent=%s", bot.intents.members)
