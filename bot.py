import asyncio
import io
import logging
import os
import time
import sys

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from plan import Plan
from ai_setup import propose
from help_content import build_help
from diagnostics import configure_logging, begin_command, discord_command, interaction_context, unwrap_error

load_dotenv()
log = logging.getLogger(__name__)
APP_BUILD = "2026.12.05-price-list-1"
locks: dict[int, asyncio.Lock] = {}


def preview(plan: Plan) -> str:
    lines = [plan.summary, "", f"Role nhân viên mới: {plan.staff_role}",
             "Role mới không có quyền quản trị. Chủ server tự gán role cho nhân viên."]
    for category in plan.categories:
        lines.append(f"\n[{category.name}]")
        for ch in category.channels:
            lines.append(f"  {ch.kind}: {ch.name} ({ch.access}) — {ch.topic}")
    return "\n".join(lines)


class Confirm(discord.ui.View):
    def __init__(self, ctx, plan):
        super().__init__(timeout=180)
        self.ctx, self.plan, self.used = ctx, plan, False

    async def interaction_check(self, interaction):
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message("Chỉ người yêu cầu được xác nhận.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Xác nhận tạo", style=discord.ButtonStyle.green)
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        interaction_context(interaction)
        log.info("setup.confirm guild=%s actor=%s", interaction.guild_id, interaction.user.id)
        if self.used:
            return await interaction.response.send_message("Bản này đã được xử lý.", ephemeral=True)
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Chỉ dùng được trong server.", ephemeral=True)
        self.used = True
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        await interaction.response.edit_message(view=self)
        member = await guild.fetch_member(interaction.user.id)
        if not member.guild_permissions.administrator:
            return await interaction.followup.send("Bạn cần quyền Administrator.", ephemeral=True)
        lock = locks.setdefault(guild.id, asyncio.Lock())
        if lock.locked():
            return await interaction.followup.send("Server đang có setup khác chạy.", ephemeral=True)
        async with lock:
            created: list[discord.Role | discord.abc.GuildChannel] = []
            try:
                assert self.ctx.bot.user is not None
                me = await guild.fetch_member(self.ctx.bot.user.id)
                if not (me.guild_permissions.manage_channels and me.guild_permissions.manage_roles):
                    raise ValueError("Bot cần Manage Channels và Manage Roles.")
                try:
                    channels = await guild.fetch_channels()
                except discord.InvalidData as exc:
                    log.warning("setup.fetch_channels_fallback guild=%s reason=%s", guild.id, exc)
                    channels = list(guild.channels)
                roles = await guild.fetch_roles()
                total = len(self.plan.categories) + sum(len(c.channels) for c in self.plan.categories)
                if len(channels) + total > 500 or len(roles) >= 250:
                    raise ValueError("Server không còn đủ chỗ cho cấu trúc mới.")
                # Avoid silent reuse of unrelated channels or staff roles.
                if any(r.name.casefold() == self.plan.staff_role.casefold() for r in roles):
                    raise ValueError("Role cùng tên đã tồn tại. Hãy yêu cầu AI dùng tên khác.")
                existing = {c.name.casefold() for c in channels if isinstance(c, discord.CategoryChannel)}
                if any(c.name.casefold() in existing for c in self.plan.categories):
                    raise ValueError("Category cùng tên đã tồn tại. Hãy yêu cầu cấu trúc khác để tránh trùng.")
                reason = f"AI setup confirmed by {member.id}"
                staff = await guild.create_role(name=self.plan.staff_role, permissions=discord.Permissions.none(), reason=reason)
                log.info("setup.role_created role=%s", staff.id)
                created.append(staff)
                for cat in self.plan.categories:
                    category = await guild.create_category(cat.name, overwrites={
                        me: discord.PermissionOverwrite(view_channel=True, manage_channels=True),
                    }, reason=reason)
                    created.append(category)
                    log.info("setup.category_created channel=%s", category.id)
                    for ch in cat.channels:
                        private = ch.access == "staff"
                        readonly = ch.access == "readonly"
                        overwrites: dict[discord.Role | discord.Member | discord.Object, discord.PermissionOverwrite] = {
                            guild.default_role: discord.PermissionOverwrite(
                                view_channel=not private,
                                send_messages=False if private or readonly else None,
                                add_reactions=False if private or readonly else None,
                                create_public_threads=False if private or readonly else None,
                                create_private_threads=False if private or readonly else None,
                                send_messages_in_threads=False if private or readonly else None,
                                connect=False if private or readonly else None,
                            ),
                            staff: discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                read_message_history=True, connect=True, speak=True),
                            me: discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                read_message_history=True, manage_channels=True, connect=True),
                        }
                        new: discord.TextChannel | discord.VoiceChannel
                        if ch.kind == "text":
                            new = await guild.create_text_channel(ch.name, category=category,
                                topic=ch.topic, overwrites=overwrites, reason=reason)
                        else:
                            new = await guild.create_voice_channel(ch.name, category=category,
                                overwrites=overwrites, reason=reason)
                        created.append(new)
                        log.info("setup.channel_created channel=%s kind=%s access=%s", new.id, ch.kind, ch.access)
                log.info("setup.completed resources=%s", len(created))
                await interaction.followup.send(f"Đã tạo {len(created)} tài nguyên. Bạn có thể gán role {staff.mention} cho nhân viên.",
                                                allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                log.exception("setup.failed rollback_resources=%s", len(created))
                remaining = []
                for resource in reversed(created):
                    try:
                        await resource.delete(reason="Rollback incomplete AI setup")
                    except discord.HTTPException:
                        log.exception("setup.rollback_failed resource=%s", resource.id)
                        remaining.append(str(resource.id))
                log.warning("setup.rollback_finished remaining=%s", remaining)
                text = "Setup không thành công. Kiểm tra quyền bot, tên trùng và giới hạn server."
                text += (" Chưa dọn được các ID: " + ", ".join(remaining)) if remaining else " Đã dọn tài nguyên vừa tạo."
                await interaction.followup.send(text, ephemeral=True)
        self.stop()

    @discord.ui.button(label="Hủy", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        interaction_context(interaction)
        if self.used:
            return await interaction.response.send_message("Bản setup này đang được xử lý hoặc đã kết thúc.", ephemeral=True)
        self.used = True
        log.info("setup.cancelled")
        self.stop()
        await interaction.response.edit_message(content="Đã hủy setup.", view=None)


class Bot(commands.Bot):
    async def setup_hook(self):
        log.info("startup.extension_loading extension=store")
        await self.load_extension("store")
        log.info("startup.extension_loaded extension=store")
        log.info("startup.extension_loading extension=order_workflow")
        await self.load_extension("order_workflow")
        log.info("startup.extension_loaded extension=order_workflow")
        log.info("startup.extension_loading extension=community")
        await self.load_extension("community")
        log.info("startup.extension_loaded extension=community")
        log.info("startup.extension_loading extension=dashboard")
        await self.load_extension("dashboard")
        log.info("startup.extension_loaded extension=dashboard")
        test = os.getenv("TEST_GUILD_ID")
        if test:
            guild = discord.Object(id=int(test))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("startup.commands_synced scope=guild guild=%s commands=%s", guild.id, len(synced))
        else:
            synced = await self.tree.sync()
            log.info("startup.commands_synced scope=global commands=%s", len(synced))

    async def close(self):
        log.info("shutdown.started")
        if "dashboard" in self.extensions:
            await self.unload_extension("dashboard")
        if "community" in self.extensions:
            await self.unload_extension("community")
        if "order_workflow" in self.extensions:
            await self.unload_extension("order_workflow")
        if "store" in self.extensions:
            await self.unload_extension("store")
        await super().close()
        log.info("shutdown.completed")


intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = Bot(command_prefix="!", intents=intents, help_command=None, allowed_mentions=discord.AllowedMentions.none())


@bot.before_invoke
async def log_command_started(ctx):
    begin_command(ctx)
    log.info("command.started command=%s mode=%s", ctx.command.qualified_name,
             "slash" if ctx.interaction else "prefix")


@bot.after_invoke
async def log_command_finished(ctx):
    log.info("command.finished command=%s failed=%s elapsed_ms=%.0f", ctx.command.qualified_name,
             ctx.command_failed, (time.monotonic() - getattr(ctx, "log_started", time.monotonic())) * 1000)


@bot.event
async def on_disconnect():
    log.warning("gateway.disconnected waiting_for_reconnect=true")


@bot.event
async def on_resumed():
    log.info("gateway.resumed")


@bot.event
async def on_error(event, *args, **kwargs):
    log.exception("discord.event_failed event=%s", event)


@discord_command(bot.hybrid_command(name="help", description="Hướng dẫn setup AI, mua hàng và quản lý cửa hàng"))
@app_commands.describe(topic="Phần hướng dẫn muốn xem")
@app_commands.choices(topic=[app_commands.Choice(name=name, value=value) for name, value in (
    ("Tất cả", "all"), ("Setup AI", "setup"), ("Cửa hàng", "store"),
    ("Nhân viên", "staff"), ("Admin", "admin"), ("Auto-role và lời chào", "community"), ("Web quản trị", "dashboard"))])
async def help_command(ctx: commands.Context, topic: str = "all"):
    topic = topic.lower().strip()
    if topic not in ("all", "setup", "store", "staff", "admin", "community", "dashboard"):
        return await ctx.send("Dùng /help với topic: all, setup, store, staff, admin, community hoặc dashboard.", ephemeral=True)
    await ctx.send(embed=build_help(topic), ephemeral=True)


@bot.event
async def on_ready():
    log.info("Bot online | bot_id=%s | servers=%s", bot.user.id, len(bot.guilds))


@bot.hybrid_command(name="setup", description="AI đề xuất cấu trúc server theo yêu cầu")
@app_commands.describe(describe="Mô tả server bạn muốn xây dựng")
@commands.guild_only()
@commands.has_guild_permissions(administrator=True)
@commands.bot_has_guild_permissions(manage_channels=True, manage_roles=True)
@commands.cooldown(1, 60, commands.BucketType.guild)
@commands.max_concurrency(1, per=commands.BucketType.guild, wait=False)
async def setup_command(ctx: commands.Context, *, describe: str):
    if not 10 <= len(describe) <= 2000:
        return await ctx.send("Mô tả cần từ 10 đến 2000 ký tự.", ephemeral=True)
    await ctx.defer(ephemeral=True)
    try:
        plan = await propose(describe)
    except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
        log.warning("setup.plan_failed error_type=%s", type(exc).__name__, exc_info=True)
        text = str(exc) if isinstance(exc, ValueError) else "Không kết nối được AI. Thử lại sau."
        return await ctx.send(text, ephemeral=True)
    data = preview(plan).encode("utf-8")
    log.info("setup.preview_ready categories=%s channels=%s", len(plan.categories),
             sum(len(category.channels) for category in plan.categories))
    await ctx.send("Bản đề xuất đính kèm: public = công khai; readonly = chỉ nhân viên gửi; staff = nội bộ. "
                   "Tạo mới theo bản này, không xóa kênh cũ. Xác nhận trong 3 phút. "
                   "Role khác có quyền ghi đè hoặc Administrator vẫn có thể truy cập theo quyền Discord.",
                   file=discord.File(io.BytesIO(data), filename="setup-preview.txt"),
                   view=Confirm(ctx, plan), ephemeral=True)


@bot.event
async def on_command_error(ctx, error):
    if ctx.command and ctx.command.has_error_handler():
        return
    if ctx.cog and ctx.cog.has_error_handler():
        return
    if isinstance(error, commands.CommandNotFound):
        return
    begin_command(ctx)
    original = unwrap_error(error)
    if isinstance(error, commands.UserInputError):
        text = "Dùng /setup describe: mô tả hoặc !setup mô tả server."
    elif isinstance(error, (commands.CheckFailure, commands.CommandOnCooldown, commands.MaxConcurrencyReached)):
        text = "Cần quyền Administrator, bot cần Manage Channels/Manage Roles; mỗi server chờ 60 giây giữa các yêu cầu."
    else:
        log.error("command.failed command=%s error_type=%s", ctx.command, type(original).__name__,
                  exc_info=(type(original), original, original.__traceback__))
        text = f"Có lỗi xử lý. Mã tra log: {ctx.log_reference}."
    if isinstance(error, (commands.UserInputError, commands.CheckFailure, commands.CommandOnCooldown, commands.MaxConcurrencyReached)):
        log.warning("command.rejected command=%s error_type=%s", ctx.command, type(error).__name__)
    await ctx.send(text, ephemeral=True)


if __name__ == "__main__":
    configure_logging()
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        log.error("startup.missing_configuration variable=DISCORD_TOKEN")
        raise SystemExit("Thiếu DISCORD_TOKEN trong .env")
    log.info("startup.begin build=%s python=%s discord_py=%s", APP_BUILD, sys.version.split()[0], discord.__version__)
    try:
        bot.run(token, log_handler=None)
    except Exception:
        log.exception("startup_or_runtime.fatal")
        raise SystemExit(1) from None
