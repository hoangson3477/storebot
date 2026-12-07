BEGIN;
CREATE TABLE IF NOT EXISTS storebot.ticket_orders (
    code TEXT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    buyer_id BIGINT NOT NULL,
    seller_id BIGINT NOT NULL,
    title TEXT NOT NULL,
    amount BIGINT,
    status TEXT NOT NULL DEFAULT 'open',
    claimed_by BIGINT,
    claimed_at BIGINT,
    completed_at BIGINT,
    feedback_rating BIGINT,
    feedback_comment TEXT,
    feedback_at BIGINT,
    created_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_orders_guild_status ON storebot.ticket_orders(guild_id, status, created_at);
CREATE INDEX IF NOT EXISTS ticket_orders_channel ON storebot.ticket_orders(guild_id, channel_id);
ALTER TABLE storebot.ticket_orders ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.ticket_orders FROM PUBLIC, anon, authenticated;

CREATE TABLE IF NOT EXISTS storebot.order_channels (
    guild_id BIGINT PRIMARY KEY,
    queue_channel_id BIGINT,
    queue_message_id BIGINT,
    feedback_channel_id BIGINT
);
ALTER TABLE storebot.order_channels ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON storebot.order_channels FROM PUBLIC, anon, authenticated;
COMMIT;
