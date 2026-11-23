BEGIN;
CREATE TABLE IF NOT EXISTS storebot.community_settings (
    guild_id BIGINT PRIMARY KEY,
    welcome_channel_id BIGINT,
    welcome_message TEXT NOT NULL,
    welcome_enabled BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS storebot.community_auto_roles (
    guild_id BIGINT NOT NULL,
    role_id BIGINT NOT NULL,
    PRIMARY KEY (guild_id, role_id)
);
ALTER TABLE storebot.community_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE storebot.community_auto_roles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.community_settings, storebot.community_auto_roles FROM PUBLIC, anon, authenticated;
COMMIT;
