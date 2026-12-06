"""Guild onboarding configuration and policy shared by Discord and a future web UI."""
import string

from diagnostics import db_operation
from store_db import StoreError

DEFAULT_WELCOME = "Chào mừng {member} đến với **{server}**! Bạn là thành viên thứ {count}."
PLACEHOLDERS = {"member", "username", "server", "count"}
MAX_AUTO_ROLES = 10
RESTRICTED_PERMISSIONS = ("administrator", "manage_guild", "manage_roles", "manage_channels",
                          "ban_members", "kick_members", "moderate_members", "manage_webhooks",
                          "manage_messages", "manage_threads", "manage_nicknames", "mute_members",
                          "deafen_members", "move_members", "mention_everyone")


def validate_template(template):
    if not 1 <= len(template.strip()) <= 1500:
        raise StoreError("Lời chào cần 1–1500 ký tự.")
    try:
        for _, field, spec, conversion in string.Formatter().parse(template):
            if field is not None and (field not in PLACEHOLDERS or spec or conversion):
                raise ValueError()
    except ValueError:
        raise StoreError("Biến hợp lệ: {member}, {username}, {server}, {count}. Dùng {{ và }} để viết dấu ngoặc.") from None
    return template


def render_welcome(template, *, member, username, server, count):
    validate_template(template)
    # Only scalar values and explicit placeholders; never arbitrary attribute access.
    return template.format(member=member, username=username, server=server, count=count)[:2000]


def validate_autorole(guild, role, bot_member, actor=None):
    if role.guild.id != guild.id or role.is_default() or role.managed:
        raise StoreError("Chọn role thường trong server, không dùng @everyone hoặc role do bot/tích hợp quản lý.")
    if any(getattr(role.permissions, flag) for flag in RESTRICTED_PERMISSIONS):
        raise StoreError("Không dùng role có quyền quản trị hoặc kiểm duyệt làm auto-role cho thành viên mới.")
    if not bot_member.guild_permissions.manage_roles:
        raise StoreError("Bot cần quyền Manage Roles để tự gán role.")
    if role >= bot_member.top_role:
        raise StoreError("Kéo role cao nhất của bot lên trên role muốn tự gán.")
    if actor is not None and actor.id != guild.owner_id and role >= actor.top_role:
        raise StoreError("Bạn chỉ được cấu hình auto-role nằm dưới role cao nhất của mình.")


class CommunityService:
    """Storage uses the same transactional DB adapter as the store; no Discord dependency."""
    def __init__(self, db):
        self.db = db

    @db_operation
    def initialize(self):
        with self.db.connect(True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS community_settings (guild_id BIGINT PRIMARY KEY, "
                       "welcome_channel_id BIGINT, welcome_message TEXT NOT NULL, welcome_enabled BIGINT NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS community_auto_roles (guild_id BIGINT NOT NULL, "
                       "role_id BIGINT NOT NULL, PRIMARY KEY(guild_id,role_id))")
            if hasattr(self.db, "sslmode"):
                for table in ("community_settings", "community_auto_roles"):
                    db.execute(f"ALTER TABLE storebot.{table} ENABLE ROW LEVEL SECURITY")
                    db.execute(f"REVOKE ALL ON storebot.{table} FROM PUBLIC, anon, authenticated")

    @db_operation
    def settings(self, guild):
        with self.db.connect() as db:
            row = db.execute("SELECT * FROM community_settings WHERE guild_id=?", (guild,)).fetchone()
            roles = [row["role_id"] for row in db.execute(
                "SELECT role_id FROM community_auto_roles WHERE guild_id=? ORDER BY role_id", (guild,))]
            result = dict(row) if row else {"guild_id": guild, "welcome_channel_id": None,
                                          "welcome_message": DEFAULT_WELCOME, "welcome_enabled": 0}
            result["auto_role_ids"] = roles
            return result

    @db_operation
    def add_role(self, guild, actor, role):
        with self.db.connect(True) as db:
            rows = db.execute("SELECT role_id FROM community_auto_roles WHERE guild_id=?", (guild,)).fetchall()
            if any(row["role_id"] == role for row in rows):
                return False
            if len(rows) >= MAX_AUTO_ROLES:
                raise StoreError(f"Mỗi server tối đa {MAX_AUTO_ROLES} auto-role. Xóa role cũ trước khi thêm.")
            db.execute("INSERT INTO community_auto_roles(guild_id,role_id) VALUES(?,?)", (guild, role))
            self.db.audit(db, guild, actor, "autorole_add", str(role))
            return True

    @db_operation
    def remove_role(self, guild, actor, role):
        with self.db.connect(True) as db:
            changed = db.execute("DELETE FROM community_auto_roles WHERE guild_id=? AND role_id=?", (guild, role)).rowcount
            self.db.audit(db, guild, actor, "autorole_remove", str(role))
            return bool(changed)

    @db_operation
    def clear_roles(self, guild, actor):
        with self.db.connect(True) as db:
            db.execute("DELETE FROM community_auto_roles WHERE guild_id=?", (guild,))
            self.db.audit(db, guild, actor, "autorole_clear", "all")

    @db_operation
    def replace_roles(self, guild, actor, roles):
        if not isinstance(roles, list) or len(roles) > MAX_AUTO_ROLES or any(type(role) is not int or role <= 0 for role in roles):
            raise StoreError('Danh sách auto-role không hợp lệ.')
        roles = list(dict.fromkeys(roles))
        with self.db.connect(True) as db:
            db.execute('DELETE FROM community_auto_roles WHERE guild_id=?', (guild,))
            for role in roles:
                db.execute('INSERT INTO community_auto_roles(guild_id,role_id) VALUES(?,?)', (guild, role))
            self.db.audit(db, guild, actor, 'autorole_replace', ','.join(str(role) for role in roles))

    @db_operation
    def set_welcome(self, guild, actor, channel, message):
        validate_template(message)
        with self.db.connect(True) as db:
            db.execute("INSERT INTO community_settings(guild_id,welcome_channel_id,welcome_message,welcome_enabled) "
                       "VALUES(?,?,?,1) ON CONFLICT(guild_id) DO UPDATE SET welcome_channel_id=excluded.welcome_channel_id, "
                       "welcome_message=excluded.welcome_message,welcome_enabled=1", (guild, channel, message))
            self.db.audit(db, guild, actor, "welcome_configure", f"channel={channel}")

    @db_operation
    def disable_welcome(self, guild, actor):
        with self.db.connect(True) as db:
            db.execute("UPDATE community_settings SET welcome_enabled=0 WHERE guild_id=?", (guild,))
            self.db.audit(db, guild, actor, "welcome_disable", "disabled")
