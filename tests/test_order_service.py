from pathlib import Path
import tempfile
import unittest

from order_service import OrderService, generate_order_code, parse_amount, slugify_channel_name
from store_db import StoreDB, StoreError


class OrderServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = StoreDB(Path(self.temp.name) / "test.db")
        self.service = OrderService(self.db)
        self.service.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def test_parse_amount_supports_vietnamese_shorthand(self):
        self.assertEqual(parse_amount("45k"), 45_000)
        self.assertEqual(parse_amount("45K"), 45_000)
        self.assertEqual(parse_amount("45.5k"), 45_500)
        self.assertEqual(parse_amount("45,5k"), 45_500)
        self.assertEqual(parse_amount("1.5m"), 1_500_000)
        self.assertEqual(parse_amount("3tr"), 3_000_000)
        self.assertEqual(parse_amount("45000"), 45_000)
        self.assertEqual(parse_amount("45.000"), 45_000)
        for bad in ("", "500", "0k", "abc", "45.1234k", "2000m"):
            with self.assertRaises(StoreError):
                parse_amount(bad)

    def test_slugify_channel_name_and_code_format(self):
        self.assertEqual(slugify_channel_name("nicho 3m"), "order-nicho-3m")
        self.assertEqual(slugify_channel_name("Đơn Áo Liên Quân VIP!"), "order-don-ao-lien-quan-vip")
        self.assertEqual(slugify_channel_name("!!!"), "order-ticket")
        code = generate_order_code()
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isalnum() and code.isupper())

    def test_full_order_lifecycle_and_queue(self):
        order = self.service.create_order(1, 100, buyer_id=10, seller_id=9, title="nicho 3m")
        self.assertEqual(order["status"], "open")
        self.assertEqual(len(order["code"]), 6)

        quoted = self.service.set_amount(1, order["code"].lower(), actor_id=9, amount=45_000)
        self.assertEqual(quoted["amount"], 45_000)
        self.assertEqual(quoted["status"], "quoted")

        claimed = self.service.claim_order(1, order["code"], actor_id=9)
        self.assertEqual(claimed["status"], "claimed")
        self.assertEqual(claimed["claimed_by"], 9)

        order2 = self.service.create_order(1, 101, buyer_id=11, seller_id=9, title="skin vip")
        self.service.claim_order(1, order2["code"], actor_id=9)
        queue = self.service.queue(1)
        self.assertEqual([item["code"] for item in queue], [order["code"], order2["code"]])

        done = self.service.mark_feedback_ready(1, order["code"], actor_id=9)
        self.assertEqual(done["status"], "completed")
        self.assertEqual([item["code"] for item in self.service.queue(1)], [order2["code"]])

        with self.assertRaises(StoreError):
            self.service.submit_feedback(1, order["code"], buyer_id=999, rating=5, comment="fake")
        reviewed = self.service.submit_feedback(1, order["code"], buyer_id=10, rating=5, comment="Giao nhanh")
        self.assertEqual(reviewed["feedback_rating"], 5)
        self.assertEqual(reviewed["feedback_comment"], "Giao nhanh")
        with self.assertRaises(StoreError):
            self.service.submit_feedback(1, order["code"], buyer_id=10, rating=4, comment="twice")

    def test_cancel_and_channel_config_and_pagination(self):
        cfg = self.service.set_channels(1, 9, queue_channel_id=200, feedback_channel_id=300)
        self.assertEqual((cfg["queue_channel_id"], cfg["feedback_channel_id"]), (200, 300))
        self.service.set_queue_message(1, 200, 999)
        self.assertEqual(self.service.config(1)["queue_message_id"], 999)
        # Changing only feedback channel preserves existing queue message ID.
        cfg2 = self.service.set_channels(1, 9, queue_channel_id=200, feedback_channel_id=301)
        self.assertEqual(cfg2["queue_message_id"], 999)
        # Changing queue channel resets queue_message_id.
        cfg3 = self.service.set_channels(1, 9, queue_channel_id=201, feedback_channel_id=301)
        self.assertIsNone(cfg3["queue_message_id"])

        for idx in range(11):
            created = self.service.create_order(1, 100 + idx, buyer_id=10, seller_id=9, title=f"Order {idx}")
            if idx == 0:
                self.service.cancel_order(1, created["code"], 9)
        page1 = self.service.list_orders(1, page=1)
        page2 = self.service.list_orders(1, page=2)
        self.assertEqual((page1["total"], len(page1["items"]), len(page2["items"])), (11, 10, 1))
