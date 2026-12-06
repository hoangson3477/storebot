from pathlib import Path
import tempfile
import unittest

from catalog_service import CatalogService
from store_db import StoreDB, StoreError


class CatalogStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'test.db'
        self.db = StoreDB(self.path)
        self.service = CatalogService(self.db)
        self.service.initialize()
        self.section = self.service.save_section(1, 9, {'name':'Acc Liên Quân', 'channel_id':10, 'category_id':20})

    def tearDown(self):
        self.temp.cleanup()

    def test_inquiry_range_does_not_create_inventory_or_orders(self):
        self.service.save_entry(1, 9, self.section, {'title':'Acc reg', 'kind':'inquiry', 'price_min':35000, 'price_max':90000})
        self.service.save_entry(1, 9, self.section, {'title':'Acc nhu cầu riêng', 'kind':'inquiry'})
        entries = self.service.section(1, self.section)['entries']
        self.assertEqual([row['title'] for row in entries], ['Acc reg', 'Acc nhu cầu riêng'])
        self.assertEqual(entries[0]['price_max'], 90000)
        self.assertEqual(self.db.products(1), [])
        self.assertEqual(self.db.list_orders(1), [])

    def test_fixed_price_comes_from_current_product_and_metadata_edit_keeps_order_snapshot(self):
        self.db.add_product(1, 9, 'KEY', 'Old', '', 10000, 5)
        self.service.save_entry(1, 9, self.section, {'title':'Key', 'kind':'product', 'sku':'KEY'})
        order = self.db.reserve(1, 10, 'KEY', 1, 'manual')
        self.db.edit_product(1, 9, 'KEY', price=20000, stock_delta=1, name='New', description='Updated')
        entry = self.service.section(1, self.section)['entries'][0]
        self.assertEqual(entry['live_price'], 20000)
        self.assertEqual(self.db.order(order['code'])['total'], 10000)
        self.assertEqual(self.db.order(order['code'])['name'], 'Old')
        self.assertEqual(self.service.product(1, 'KEY')['name'], 'New')

    def test_tenant_cannot_edit_or_read_another_server_section(self):
        with self.assertRaises(StoreError):
            self.service.section(2, self.section)
        with self.assertRaises(StoreError):
            self.service.save_entry(2, 9, self.section, {'title':'No', 'kind':'inquiry'})
        with self.assertRaises(StoreError):
            self.service.delete_section(2, 9, self.section)
        with self.assertRaises(StoreError):
            self.service.by_message(2, 10, 30)

    def test_invalid_ranges_and_stock_references_are_rejected(self):
        cases = [{'title':'Range', 'kind':'inquiry', 'price_min':90000, 'price_max':35000},
                 {'title':'Range', 'kind':'inquiry', 'price_max':90000},
                 {'title':'Range', 'kind':'inquiry', 'price_min':True},
                 {'title':'Missing', 'kind':'product', 'sku':'NONE'}]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(StoreError):
                self.service.save_entry(1, 9, self.section, data)

    def test_publish_revision_and_channel_change_invalidate_old_panel(self):
        cfg = self.service.section(1, self.section)
        self.service.published(1, self.section, 10, 30, cfg['revision'])
        self.assertEqual(self.service.by_message(1, 10, 30)['id'], self.section)
        self.service.save_section(1, 9, {'name':'Moved', 'channel_id':11, 'category_id':20}, self.section)
        with self.assertRaises(StoreError):
            self.service.by_message(1, 10, 30)
        self.assertIsNone(self.service.section(1, self.section)['message_id'])

    def test_entry_limit_delete_and_cross_section_entry_scope(self):
        first = None
        for number in range(15):
            first = self.service.save_entry(1, 9, self.section, {'title':str(number), 'kind':'inquiry'})
        with self.assertRaises(StoreError):
            self.service.save_entry(1, 9, self.section, {'title':'overflow', 'kind':'inquiry'})
        other = self.service.save_section(1, 9, {'name':'Other', 'channel_id':11, 'category_id':20})
        with self.assertRaises(StoreError):
            self.service.save_entry(1, 9, other, {'title':'Wrong', 'kind':'inquiry'}, first)
        self.service.delete_section(1, 9, self.section)
        with self.db.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS total FROM catalog_entries').fetchone()['total'], 0)

    def test_config_survives_restart(self):
        reopened = CatalogService(StoreDB(self.path))
        reopened.initialize()
        self.assertEqual(reopened.section(1, self.section)['name'], 'Acc Liên Quân')
