BEGIN;
CREATE TABLE IF NOT EXISTS storebot.dashboard_sessions (
    token_hash TEXT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    csrf TEXT NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS dashboard_sessions_expires ON storebot.dashboard_sessions(expires_at);
ALTER TABLE storebot.dashboard_sessions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.dashboard_sessions FROM PUBLIC, anon, authenticated;
COMMIT;
