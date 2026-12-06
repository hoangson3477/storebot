from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from store_db import StoreDB, StoreError


class TicketRoomDBTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'test.db'
        self.db = StoreDB(self.path)
        self.db.init_tickets()
        self.db.add_product(1, 99, 'KEY', 'Game', '', 10000, 5)

    def tearDown(self):
        self.temp.cleanup()

    def test_open_room_does_not_create_order_or_reserve_stock(self):
        self.db.register_room(1, 10, 'sales', 100)
        self.assertEqual(self.db.list_orders(1), [])
        self.assertEqual(self.db.products(1)[0]['stock'], 5)
        self.assertIsNone(self.db.ticket(1, channel=100)['order_code'])

    def test_one_open_room_per_type_and_guild(self):
        self.db.register_room(1, 10, 'sales', 100)
        with self.assertRaises(StoreError):
            self.db.register_room(1, 10, 'sales', 101)
        self.db.register_room(1, 10, 'warranty', 102)
        self.db.register_room(2, 10, 'sales', 103)
        self.assertEqual(self.db.open_room(1, 10, 'warranty')['channel_id'], 102)
        self.assertIsNone(self.db.ticket(2, channel=100))

    def test_concurrent_open_does_not_create_duplicate_records(self):
        def register(channel):
            try:
                self.db.register_room(1, 10, 'sales', channel)
                return True
            except StoreError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(register, (100, 101))), 1)

    def test_close_empty_room_allows_new_room_and_preserves_old(self):
        self.db.register_room(1, 10, 'sales', 100)
        self.db.close_ticket(1, 100, 99)
        self.db.register_room(1, 10, 'sales', 101)
        self.assertEqual(self.db.ticket(1, channel=100)['closed'], 1)
        self.assertEqual(self.db.open_room(1, 10, 'sales')['channel_id'], 101)

    def test_linked_order_and_close_never_duplicate_stock_changes(self):
        self.db.register_room(1, 10, 'sales', 100)
        order = self.db.reserve(1, 10, 'KEY', 1, 'manual')
        self.db.attach_room_order(1, 10, 100, order['code'])
        self.assertEqual(self.db.ticket(1, code=order['code'])['channel_id'], 100)
        with self.assertRaises(StoreError):
            self.db.close_ticket(1, 100, 99)
        with self.assertRaises(StoreError):
            self.db.bind_ticket(order['code'], 1, 10, 101)
        self.db.manual_cancel(order['code'], 1, 10)
        self.db.close_ticket(1, 100, 99)
        self.assertEqual(self.db.products(1)[0]['stock'], 5)

    def test_cannot_attach_another_buyer_order_or_order_to_warranty(self):
        self.db.register_room(1, 10, 'sales', 100)
        self.db.register_room(1, 10, 'warranty', 101)
        order = self.db.reserve(1, 11, 'KEY', 1, 'manual')
        with self.assertRaises(StoreError):
            self.db.attach_room_order(1, 10, 100, order['code'])
        owned = self.db.reserve(1, 10, 'KEY', 1, 'manual')
        with self.assertRaises(StoreError):
            self.db.attach_room_order(1, 10, 101, owned['code'])
        with self.assertRaises(StoreError):
            self.db.attach_room_order(2, 10, 100, owned['code'])

    def test_deleted_room_is_closed_and_replacement_can_be_created(self):
        self.db.register_room(1, 10, 'sales', 100)
        self.db.forget_missing_ticket(1, 100)
        self.db.register_room(1, 10, 'sales', 101)
        self.assertEqual(self.db.ticket(1, channel=100)['closed'], 1)

    def test_panel_defaults_survive_restart_and_update(self):
        self.db.save_ticket_panel(1, 99, 'sales', 10, 20, 30)
        self.db.save_ticket_panel(1, 99, 'warranty', 11, 21, 31)
        reopened = StoreDB(self.path)
        reopened.init_tickets()
        self.assertEqual(reopened.ticket_panel(1, 'sales')['message_id'], 30)
        self.assertIsNone(reopened.ticket_panel(2, 'sales'))
        reopened.save_ticket_panel(1, 99, 'sales', 12, 22, 32)
        self.assertEqual(reopened.ticket_panel(1, 'sales')['channel_id'], 12)
        self.assertEqual(reopened.ticket_panel(1, 'warranty')['channel_id'], 11)
