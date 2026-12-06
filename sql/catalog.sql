BEGIN;
CREATE TABLE IF NOT EXISTS storebot.catalog_sections (
    id TEXT PRIMARY KEY, guild_id BIGINT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL,
    channel_id BIGINT NOT NULL, category_id BIGINT NOT NULL, message_id BIGINT UNIQUE,
    revision BIGINT NOT NULL DEFAULT 1, published_revision BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS storebot.catalog_entries (
    id TEXT PRIMARY KEY, section_id TEXT NOT NULL REFERENCES storebot.catalog_sections(id) ON DELETE CASCADE,
    title TEXT NOT NULL, description TEXT NOT NULL, kind TEXT NOT NULL, sku TEXT,
    price_min BIGINT, price_max BIGINT, sort_order BIGINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS catalog_sections_guild ON storebot.catalog_sections(guild_id);
CREATE INDEX IF NOT EXISTS catalog_entries_section ON storebot.catalog_entries(section_id);
ALTER TABLE storebot.catalog_sections ENABLE ROW LEVEL SECURITY;
ALTER TABLE storebot.catalog_entries ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.catalog_sections, storebot.catalog_entries FROM PUBLIC, anon, authenticated;
CREATE TABLE IF NOT EXISTS storebot.store_panels (
    message_id BIGINT PRIMARY KEY, guild_id BIGINT NOT NULL, channel_id BIGINT NOT NULL,
    section_id TEXT UNIQUE REFERENCES storebot.catalog_sections(id) ON DELETE CASCADE,
    snapshot TEXT NOT NULL
);
ALTER TABLE storebot.store_panels ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.store_panels FROM PUBLIC, anon, authenticated;
COMMIT;
