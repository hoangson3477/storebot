BEGIN;
CREATE TABLE IF NOT EXISTS storebot.ticket_panels (
    guild_id BIGINT NOT NULL, kind TEXT NOT NULL, channel_id BIGINT NOT NULL,
    category_id BIGINT NOT NULL, message_id BIGINT, PRIMARY KEY(guild_id,kind)
);
CREATE TABLE IF NOT EXISTS storebot.ticket_rooms (
    channel_id BIGINT PRIMARY KEY, guild_id BIGINT NOT NULL, buyer_id BIGINT NOT NULL,
    kind TEXT NOT NULL, closed BIGINT NOT NULL DEFAULT 0,
    order_code BIGINT UNIQUE REFERENCES storebot.orders(code), created_at BIGINT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ticket_room_open ON storebot.ticket_rooms(guild_id,buyer_id,kind) WHERE closed=0;
ALTER TABLE storebot.ticket_panels ENABLE ROW LEVEL SECURITY;
ALTER TABLE storebot.ticket_rooms ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.ticket_panels, storebot.ticket_rooms FROM PUBLIC, anon, authenticated;
COMMIT;
