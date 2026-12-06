"""Per-channel catalog drafts and entries, independent from HTTP/Discord views."""
import json
import secrets

from diagnostics import db_operation
from store_db import StoreError


def text(value, label, maximum, *, required=True):
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise StoreError(f"{label}: {'1' if required else '0'}–{maximum} ký tự.")
    return value.strip()


def money_value(value, *, optional=False):
    if optional and value in (None, ""):
        return None
    if type(value) is not int or not 1000 <= value <= 1_000_000_000:
        raise StoreError("Giá cần là số nguyên từ 1.000 đến 1 tỷ đồng.")
    return value


class CatalogService:
    def __init__(self, db):
        self.db = db

    @db_operation
    def initialize(self):
        with self.db.connect(True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS catalog_sections (id TEXT PRIMARY KEY, guild_id BIGINT NOT NULL, "
                       "name TEXT NOT NULL, description TEXT NOT NULL, channel_id BIGINT NOT NULL, category_id BIGINT NOT NULL, "
                       "message_id BIGINT UNIQUE, revision BIGINT NOT NULL DEFAULT 1, published_revision BIGINT NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS catalog_entries (id TEXT PRIMARY KEY, section_id TEXT NOT NULL "
                       "REFERENCES catalog_sections(id) ON DELETE CASCADE, title TEXT NOT NULL, description TEXT NOT NULL, "
                       "kind TEXT NOT NULL, sku TEXT, price_min BIGINT, price_max BIGINT, sort_order BIGINT NOT NULL DEFAULT 0)")
            db.execute("CREATE INDEX IF NOT EXISTS catalog_sections_guild ON catalog_sections(guild_id)")
            db.execute("CREATE INDEX IF NOT EXISTS catalog_entries_section ON catalog_entries(section_id)")
            db.execute("CREATE TABLE IF NOT EXISTS store_panels (message_id BIGINT PRIMARY KEY, guild_id BIGINT NOT NULL, "
                       "channel_id BIGINT NOT NULL, section_id TEXT UNIQUE REFERENCES catalog_sections(id) ON DELETE CASCADE, "
                       "snapshot TEXT NOT NULL)")
            # Older published panels have no snapshot. Never publish an unsaved draft on upgrade.
            existing = db.execute("SELECT s.* FROM catalog_sections s LEFT JOIN store_panels p ON p.section_id=s.id "
                                  "WHERE s.message_id IS NOT NULL AND p.message_id IS NULL AND s.revision=s.published_revision").fetchall()
            for row in existing:
                section = dict(row)
                section['entries'] = self.entries(db, row['guild_id'], row['id'])
                section['refresh'] = True
                self.save_panel(db, row['guild_id'], row['channel_id'], row['message_id'], section)
            if hasattr(self.db, "sslmode"):
                for table in ("catalog_sections", "catalog_entries", "store_panels"):
                    db.execute(f"ALTER TABLE storebot.{table} ENABLE ROW LEVEL SECURITY")
                    db.execute(f"REVOKE ALL ON storebot.{table} FROM PUBLIC, anon, authenticated")

    @staticmethod
    def require_section(db, guild, section_id):
        row = db.execute("SELECT * FROM catalog_sections WHERE guild_id=? AND id=?", (guild, section_id)).fetchone()
        if not row:
            raise StoreError("Không tìm thấy danh mục trong server này.")
        return dict(row)

    @db_operation
    def sections(self, guild):
        with self.db.connect() as db:
            sections = [dict(row) for row in db.execute("SELECT * FROM catalog_sections WHERE guild_id=? ORDER BY name,id", (guild,))]
            for section in sections:
                section['entries'] = self.entries(db, guild, section['id'])
            return sections

    @db_operation
    def section(self, guild, section_id):
        with self.db.connect() as db:
            section = self.require_section(db, guild, section_id)
            section['entries'] = self.entries(db, guild, section_id)
            return section

    @staticmethod
    def entries(db, guild, section_id):
        return [dict(row) for row in db.execute(
            "SELECT e.*,p.price AS live_price,p.stock AS live_stock,p.active AS live_active FROM catalog_entries e "
            "LEFT JOIN products p ON p.guild_id=? AND p.sku=e.sku WHERE e.section_id=? ORDER BY e.sort_order,e.id",
            (guild, section_id))]

    @db_operation
    def by_message(self, guild, channel, message):
        with self.db.connect() as db:
            row = db.execute("SELECT id FROM catalog_sections WHERE guild_id=? AND channel_id=? AND message_id=?",
                             (guild, channel, message)).fetchone()
        if not row:
            raise StoreError("Panel đã đổi hoặc ngừng sử dụng. Hãy mở panel mới nhất.")
        return self.section(guild, row['id'])

    @db_operation
    def save_section(self, guild, actor, data, section_id=None):
        name = text(data.get('name'), 'Tên danh mục', 100)
        description = text(data.get('description', ''), 'Mô tả danh mục', 800, required=False)
        channel, category = data.get('channel_id'), data.get('category_id', 0)
        if type(channel) is not int or channel <= 0 or type(category) is not int or category < 0:
            raise StoreError("Chọn kênh đăng bảng giá.")
        with self.db.connect(True) as db:
            if section_id:
                old = self.require_section(db, guild, section_id)
                db.execute("UPDATE catalog_sections SET name=?,description=?,channel_id=?,category_id=?,revision=revision+1, "
                           "message_id=? WHERE id=? AND guild_id=?", (name, description, channel, category,
                           old['message_id'] if old['channel_id'] == channel else None, section_id, guild))
            else:
                count = db.execute("SELECT count(*) AS total FROM catalog_sections WHERE guild_id=?", (guild,)).fetchone()['total']
                if count >= 30:
                    raise StoreError("Mỗi server tối đa 30 danh mục.")
                section_id = secrets.token_hex(8)
                db.execute("INSERT INTO catalog_sections(id,guild_id,name,description,channel_id,category_id) VALUES(?,?,?,?,?,?)",
                           (section_id, guild, name, description, channel, category))
            self.db.audit(db, guild, actor, "catalog_section_save", section_id)
        return section_id

    @db_operation
    def save_entry(self, guild, actor, section_id, data, entry_id=None):
        title = text(data.get('title'), 'Tên mục', 100)
        description = text(data.get('description', ''), 'Mô tả mục', 300, required=False)
        kind = data.get('kind')
        if kind not in ('product', 'inquiry'):
            raise StoreError("Chọn loại: product (sản phẩm có giá cố định) hoặc inquiry (trao đổi qua ticket).")
        low = money_value(data.get('price_min'), optional=True)
        high = money_value(data.get('price_max'), optional=True)
        if high is not None and (low is None or high < low):
            raise StoreError("Giá tối đa cần lớn hơn hoặc bằng giá tối thiểu.")
        sku = text(data.get('sku', ''), 'SKU', 32, required=kind == 'product').upper() or None
        if kind == 'product' and (low is not None or high is not None):
            raise StoreError("Sản phẩm cố định dùng giá thực trong kho; không nhập giá khoảng.")
        if kind == 'inquiry':
            sku = None
        with self.db.connect(True) as db:
            self.require_section(db, guild, section_id)
            if kind == 'product' and not db.execute("SELECT 1 FROM products WHERE guild_id=? AND sku=? AND active=1", (guild, sku)).fetchone():
                raise StoreError("SKU không tồn tại hoặc đang ẩn. Thêm/bật sản phẩm trong tab Sản phẩm trước.")
            if entry_id:
                if not db.execute("SELECT 1 FROM catalog_entries WHERE section_id=? AND id=?", (section_id, entry_id)).fetchone():
                    raise StoreError("Không tìm thấy mục trong danh mục này.")
                db.execute("UPDATE catalog_entries SET title=?,description=?,kind=?,sku=?,price_min=?,price_max=? WHERE id=? AND section_id=?",
                           (title, description, kind, sku, low, high, entry_id, section_id))
            else:
                count = db.execute("SELECT count(*) AS total FROM catalog_entries WHERE section_id=?", (section_id,)).fetchone()['total']
                if count >= 15:
                    raise StoreError("Mỗi panel tối đa 15 mục để dễ xem trên Discord.")
                entry_id = secrets.token_hex(8)
                rank = db.execute("SELECT coalesce(max(sort_order),0)+1 AS next_rank FROM catalog_entries WHERE section_id=?",
                                  (section_id,)).fetchone()['next_rank']
                db.execute("INSERT INTO catalog_entries(id,section_id,title,description,kind,sku,price_min,price_max,sort_order) VALUES(?,?,?,?,?,?,?,?,?)",
                           (entry_id, section_id, title, description, kind, sku, low, high, rank))
            db.execute("UPDATE catalog_sections SET revision=revision+1 WHERE id=?", (section_id,))
            self.db.audit(db, guild, actor, "catalog_entry_save", f"section={section_id},entry={entry_id}")
        return entry_id

    @db_operation
    def delete_entry(self, guild, actor, section_id, entry_id):
        with self.db.connect(True) as db:
            self.require_section(db, guild, section_id)
            db.execute("DELETE FROM catalog_entries WHERE section_id=? AND id=?", (section_id, entry_id))
            db.execute("UPDATE catalog_sections SET revision=revision+1 WHERE id=?", (section_id,))
            self.db.audit(db, guild, actor, "catalog_entry_delete", entry_id)

    @db_operation
    def delete_section(self, guild, actor, section_id):
        with self.db.connect(True) as db:
            self.require_section(db, guild, section_id)
            db.execute("DELETE FROM catalog_sections WHERE guild_id=? AND id=?", (guild, section_id))
            self.db.audit(db, guild, actor, "catalog_section_delete", section_id)

    @db_operation
    def published(self, guild, section_id, channel, message, revision, snapshot=None):
        with self.db.connect(True) as db:
            changed = db.execute("UPDATE catalog_sections SET message_id=?,published_revision=? WHERE guild_id=? AND id=? AND channel_id=?",
                                 (message, revision, guild, section_id, channel)).rowcount
            if not changed:
                raise StoreError("Danh mục thay đổi khi đang đăng. Hãy đăng lại panel.")

            if snapshot is not None:
                db.execute("DELETE FROM store_panels WHERE section_id=?", (section_id,))
                self.save_panel(db, guild, channel, message, snapshot)

    @staticmethod
    def save_panel(db, guild, channel, message, snapshot):
        db.execute("INSERT INTO store_panels(guild_id,channel_id,message_id,section_id,snapshot) VALUES(?,?,?,?,?)",
                   (guild, channel, message, snapshot.get('id'), json.dumps(snapshot, ensure_ascii=False)))

    def track_storefront(self, guild, channel, message, snapshot):
        with self.db.connect(True) as db:
            self.save_panel(db, guild, channel, message, snapshot)

    def pending_panels(self):
        with self.db.connect() as db:
            panels = db.execute("SELECT p.*,t.channel_id AS sales_channel_id FROM store_panels p "
                                "LEFT JOIN catalog_sections s ON p.section_id=s.id "
                                "LEFT JOIN ticket_panels t ON t.guild_id=p.guild_id AND t.kind='sales' "
                                "WHERE p.section_id IS NULL OR s.message_id=p.message_id").fetchall()
            if not panels:
                return []
            products = {}
            for row in db.execute("SELECT guild_id,sku,name,price,stock,active FROM products "
                                  "WHERE guild_id IN (SELECT guild_id FROM store_panels) ORDER BY id"):
                products.setdefault(row['guild_id'], {})[row['sku']] = dict(row)
        changes = []
        for panel in panels:
            snapshot = json.loads(panel['snapshot'])
            inventory = products.get(panel['guild_id'], {})
            changed = snapshot.pop('refresh', False)
            if 'sales_channel_id' not in snapshot or snapshot['sales_channel_id'] != panel['sales_channel_id']:
                snapshot['sales_channel_id'] = panel['sales_channel_id']
                changed = True
            if panel['section_id']:
                for entry in snapshot['entries']:
                    if entry['kind'] != 'product':
                        continue
                    product = inventory.get(entry['sku'], {})
                    for key in ('active', 'price', 'stock'):
                        if entry.get('live_' + key) != product.get(key):
                            entry['live_' + key] = product.get(key)
                            changed = True
            else:
                offset = (snapshot['page'] - 1) * 10
                rows = [row for row in inventory.values() if row['active']][offset:offset + 10]
                changed = changed or snapshot['rows'] != rows
                snapshot['rows'] = rows
            if changed:
                changes.append((dict(panel), snapshot))
        return changes

    def panel_synced(self, message, snapshot):
        with self.db.connect(True) as db:
            if snapshot is None:
                db.execute("DELETE FROM store_panels WHERE message_id=?", (message,))
            else:
                db.execute("UPDATE store_panels SET snapshot=? WHERE message_id=?",
                           (json.dumps(snapshot, ensure_ascii=False), message))

    def product(self, guild, sku):
        with self.db.connect() as db:
            row = db.execute("SELECT * FROM products WHERE guild_id=? AND sku=?", (guild, sku)).fetchone()
            return dict(row) if row else None

    def products(self, guild, page=1):
        with self.db.connect() as db:
            count = db.execute("SELECT count(*) AS total FROM products WHERE guild_id=?", (guild,)).fetchone()['total']
            rows = [dict(row) for row in db.execute("SELECT * FROM products WHERE guild_id=? ORDER BY id LIMIT 50 OFFSET ?",
                                                   (guild, (page - 1) * 50))]
        return {'items': rows, 'total': count, 'page': page}
