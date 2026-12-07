"""Simplified ticket-based order service: open -> quoted -> claimed -> completed -> feedback."""
from decimal import Decimal, InvalidOperation
import re
import secrets
import time

from diagnostics import db_operation, to_ascii_log
from store_db import StoreError

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def parse_amount(raw: str) -> int:
    """Parse amounts like '45k', '45.5k', '1.5m', '1tr', '45000', '45.000' into VND integer."""
    if not isinstance(raw, str):
        raise StoreError("Số tiền không hợp lệ. Ví dụ: 45k, 1.5m, 50000.")
    cleaned = raw.strip().lower().replace(" ", "")
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)(k|m|tr)", cleaned)
    if match:
        number_str, unit = match.groups()
        multiplier = 1_000 if unit == "k" else 1_000_000
        try:
            value = Decimal(number_str.replace(",", ".")) * multiplier
        except InvalidOperation as exc:
            raise StoreError("Số tiền không hợp lệ. Ví dụ: 45k, 1.5m, 50000.") from exc
        if value != value.to_integral_value():
            raise StoreError("Số tiền phải là số nguyên đồng.")
        amount = int(value)
    elif re.fullmatch(r"[0-9]+", cleaned):
        amount = int(cleaned)
    elif re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{3})+", cleaned):
        amount = int(cleaned.replace(".", "").replace(",", ""))
    else:
        raise StoreError("Số tiền không hợp lệ. Ví dụ: 45k, 1.5m, 50000.")
    if not 1_000 <= amount <= 1_000_000_000:
        raise StoreError("Số tiền cần từ 1.000đ đến 1 tỷ đồng.")
    return amount


def slugify_channel_name(title: str, prefix: str = "order") -> str:
    """Convert order title into a valid Discord text-channel slug."""
    ascii_title = to_ascii_log(title).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title).strip("-")
    if not slug:
        return f"{prefix}-ticket"[:100]
    return f"{prefix}-{slug}"[:100].rstrip("-")


def generate_order_code() -> str:
    """Return a 6-character uppercase alphanumeric transfer/order code."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))


class OrderService:
    def __init__(self, db):
        self.db = db

    @db_operation
    def initialize(self):
        with self.db.connect(True) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS ticket_orders ("
                "code TEXT PRIMARY KEY, guild_id BIGINT NOT NULL, channel_id BIGINT NOT NULL, "
                "buyer_id BIGINT NOT NULL, seller_id BIGINT NOT NULL, title TEXT NOT NULL, "
                "amount BIGINT, status TEXT NOT NULL DEFAULT 'open', "
                "claimed_by BIGINT, claimed_at BIGINT, completed_at BIGINT, "
                "feedback_rating BIGINT, feedback_comment TEXT, feedback_at BIGINT, "
                "created_at BIGINT NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS ticket_orders_guild_status ON ticket_orders(guild_id, status, created_at)")
            db.execute("CREATE INDEX IF NOT EXISTS ticket_orders_channel ON ticket_orders(guild_id, channel_id)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS order_channels ("
                "guild_id BIGINT PRIMARY KEY, queue_channel_id BIGINT, "
                "queue_message_id BIGINT, feedback_channel_id BIGINT)"
            )
            if hasattr(self.db, "sslmode"):
                for table in ("ticket_orders", "order_channels"):
                    db.execute(f"ALTER TABLE storebot.{table} ENABLE ROW LEVEL SECURITY")
                    db.execute(f"REVOKE ALL ON storebot.{table} FROM PUBLIC, anon, authenticated")

    @db_operation
    def config(self, guild_id: int) -> dict:
        with self.db.connect() as db:
            row = db.execute("SELECT * FROM order_channels WHERE guild_id=?", (guild_id,)).fetchone()
            return dict(row) if row else {
                "guild_id": guild_id,
                "queue_channel_id": None,
                "queue_message_id": None,
                "feedback_channel_id": None,
            }

    @db_operation
    def set_channels(self, guild_id: int, actor_id: int, queue_channel_id: int | None,
                     feedback_channel_id: int | None, queue_message_id: int | None = None) -> dict:
        with self.db.connect(True) as db:
            existing = db.execute("SELECT * FROM order_channels WHERE guild_id=?", (guild_id,)).fetchone()
            message_id = queue_message_id
            if message_id is None and existing and existing["queue_channel_id"] == queue_channel_id:
                message_id = existing["queue_message_id"]
            db.execute(
                "INSERT INTO order_channels(guild_id, queue_channel_id, queue_message_id, feedback_channel_id) "
                "VALUES(?,?,?,?) ON CONFLICT(guild_id) DO UPDATE SET "
                "queue_channel_id=excluded.queue_channel_id, queue_message_id=excluded.queue_message_id, "
                "feedback_channel_id=excluded.feedback_channel_id",
                (guild_id, queue_channel_id, message_id, feedback_channel_id),
            )
            self.db.audit(db, guild_id, actor_id, "order_channels_set", f"q={queue_channel_id} fb={feedback_channel_id}")
            row = db.execute("SELECT * FROM order_channels WHERE guild_id=?", (guild_id,)).fetchone()
            return dict(row)

    @db_operation
    def set_queue_message(self, guild_id: int, channel_id: int, message_id: int) -> None:
        with self.db.connect(True) as db:
            db.execute(
                "INSERT INTO order_channels(guild_id, queue_channel_id, queue_message_id, feedback_channel_id) "
                "VALUES(?,?,?,NULL) ON CONFLICT(guild_id) DO UPDATE SET "
                "queue_channel_id=excluded.queue_channel_id, queue_message_id=excluded.queue_message_id",
                (guild_id, channel_id, message_id),
            )

    @db_operation
    def create_order(self, guild_id: int, channel_id: int, buyer_id: int, seller_id: int, title: str) -> dict:
        clean_title = " ".join((title or "").split()).strip()
        if not 1 <= len(clean_title) <= 80:
            raise StoreError("Tên đơn hàng cần 1–80 ký tự.")
        now = int(time.time())
        with self.db.connect(True) as db:
            for _ in range(20):
                code = generate_order_code()
                if db.execute("SELECT 1 FROM ticket_orders WHERE code=?", (code,)).fetchone():
                    continue
                try:
                    db.execute(
                        "INSERT INTO ticket_orders(code, guild_id, channel_id, buyer_id, seller_id, title, status, created_at) "
                        "VALUES(?,?,?,?,?,?,'open',?)",
                        (code, guild_id, channel_id, buyer_id, seller_id, clean_title, now),
                    )
                except self.db.integrity_errors:
                    continue
                self.db.audit(db, guild_id, seller_id, "ticket_order_new", f"{code}:{clean_title}")
                return dict(db.execute("SELECT * FROM ticket_orders WHERE code=?", (code,)).fetchone())
        raise StoreError("Không tạo được mã đơn duy nhất. Hãy thử lại.")

    @staticmethod
    def _require(db, guild_id: int, code: str) -> dict:
        normalized = (code or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{6}", normalized):
            raise StoreError("Mã đơn gồm đúng 6 ký tự chữ/số.")
        row = db.execute(
            "SELECT * FROM ticket_orders WHERE guild_id=? AND code=?",
            (guild_id, normalized),
        ).fetchone()
        if not row:
            raise StoreError("Không tìm thấy mã đơn này trong server.")
        return dict(row)

    @db_operation
    def get_order(self, guild_id: int, code: str) -> dict:
        with self.db.connect() as db:
            return self._require(db, guild_id, code)

    @db_operation
    def set_amount(self, guild_id: int, code: str, actor_id: int, amount: int) -> dict:
        if type(amount) is not int or not 1_000 <= amount <= 1_000_000_000:
            raise StoreError("Số tiền cần là số nguyên từ 1.000đ đến 1 tỷ đồng.")
        with self.db.connect(True) as db:
            order = self._require(db, guild_id, code)
            if order["status"] not in ("open", "quoted"):
                raise StoreError("Chỉ báo giá / tạo QR cho đơn đang mở hoặc chờ thanh toán.")
            db.execute(
                "UPDATE ticket_orders SET amount=?, status='quoted' WHERE guild_id=? AND code=?",
                (amount, guild_id, order["code"]),
            )
            self.db.audit(db, guild_id, actor_id, "ticket_order_quote", f"{order['code']}:{amount}")
            return dict(db.execute("SELECT * FROM ticket_orders WHERE code=?", (order["code"],)).fetchone())

    @db_operation
    def claim_order(self, guild_id: int, code: str, actor_id: int) -> dict:
        now = int(time.time())
        with self.db.connect(True) as db:
            order = self._require(db, guild_id, code)
            if order["status"] not in ("open", "quoted"):
                raise StoreError("Chỉ claim đơn chưa hoàn thành và chưa vào hàng đợi.")
            db.execute(
                "UPDATE ticket_orders SET status='claimed', claimed_by=?, claimed_at=? WHERE guild_id=? AND code=?",
                (actor_id, now, guild_id, order["code"]),
            )
            self.db.audit(db, guild_id, actor_id, "ticket_order_claim", order["code"])
            return dict(db.execute("SELECT * FROM ticket_orders WHERE code=?", (order["code"],)).fetchone())

    @db_operation
    def mark_feedback_ready(self, guild_id: int, code: str, actor_id: int) -> dict:
        now = int(time.time())
        with self.db.connect(True) as db:
            order = self._require(db, guild_id, code)
            if order["status"] == "cancelled":
                raise StoreError("Không thể gửi đánh giá cho đơn đã hủy.")
            if order["status"] != "completed":
                db.execute(
                    "UPDATE ticket_orders SET status='completed', completed_at=? WHERE guild_id=? AND code=?",
                    (now, guild_id, order["code"]),
                )
                self.db.audit(db, guild_id, actor_id, "ticket_order_done", order["code"])
            return dict(db.execute("SELECT * FROM ticket_orders WHERE code=?", (order["code"],)).fetchone())

    @db_operation
    def submit_feedback(self, guild_id: int, code: str, buyer_id: int, rating: int, comment: str) -> dict:
        if type(rating) is not int or not 1 <= rating <= 5:
            raise StoreError("Chọn số sao từ 1 đến 5.")
        clean_comment = (comment or "").strip()
        if len(clean_comment) > 800:
            raise StoreError("Nhận xét tối đa 800 ký tự.")
        now = int(time.time())
        with self.db.connect(True) as db:
            order = self._require(db, guild_id, code)
            if order["buyer_id"] != buyer_id:
                raise StoreError("Chỉ khách mua của đơn này mới được đánh giá.")
            if order["status"] == "cancelled":
                raise StoreError("Không thể đánh giá đơn đã hủy.")
            if order["feedback_at"] is not None:
                raise StoreError("Bạn đã đánh giá đơn hàng này rồi.")
            completed_at = order["completed_at"] or now
            db.execute(
                "UPDATE ticket_orders SET status='completed', completed_at=?, "
                "feedback_rating=?, feedback_comment=?, feedback_at=? WHERE guild_id=? AND code=?",
                (completed_at, rating, clean_comment, now, guild_id, order["code"]),
            )
            self.db.audit(db, guild_id, buyer_id, "ticket_order_feedback", f"{order['code']}:{rating}")
            return dict(db.execute("SELECT * FROM ticket_orders WHERE code=?", (order["code"],)).fetchone())

    @db_operation
    def cancel_order(self, guild_id: int, code: str, actor_id: int) -> dict:
        with self.db.connect(True) as db:
            order = self._require(db, guild_id, code)
            if order["status"] == "completed":
                raise StoreError("Đơn đã hoàn thành, không thể hủy.")
            if order["status"] == "cancelled":
                return order
            db.execute(
                "UPDATE ticket_orders SET status='cancelled' WHERE guild_id=? AND code=?",
                (guild_id, order["code"]),
            )
            self.db.audit(db, guild_id, actor_id, "ticket_order_cancel", order["code"])
            return dict(db.execute("SELECT * FROM ticket_orders WHERE code=?", (order["code"],)).fetchone())

    @db_operation
    def queue(self, guild_id: int) -> list[dict]:
        with self.db.connect() as db:
            rows = db.execute(
                "SELECT * FROM ticket_orders WHERE guild_id=? AND status='claimed' "
                "ORDER BY claimed_at ASC, created_at ASC",
                (guild_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    @db_operation
    def list_orders(self, guild_id: int, page: int = 1, limit: int = 10) -> dict:
        offset = (max(1, page) - 1) * limit
        with self.db.connect() as db:
            total = db.execute(
                "SELECT count(*) AS total FROM ticket_orders WHERE guild_id=?",
                (guild_id,),
            ).fetchone()["total"]
            rows = db.execute(
                "SELECT * FROM ticket_orders WHERE guild_id=? ORDER BY created_at DESC, code DESC LIMIT ? OFFSET ?",
                (guild_id, limit, offset),
            ).fetchall()
            return {"items": [dict(row) for row in rows], "total": total, "page": page}
