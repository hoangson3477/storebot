from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from catalog_service import CatalogService
from catalog_discord import CatalogManager, CatalogBuyModal, CatalogOrderButton
from store_db import StoreDB


class CatalogInteractionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = StoreDB(Path(self.temp.name) / 'test.db')
        self.db.init_tickets()
        self.service = CatalogService(self.db)
        self.service.initialize()
        self.section = self.service.save_section(1, 9, {'name':'Acc LQ', 'channel_id':100, 'category_id':200})
        self.entry = self.service.save_entry(1, 9, self.section, {'title':'Acc reg', 'kind':'inquiry', 'price_min':35000, 'price_max':90000})
        self.service.published(1, self.section, 100, 300, 2)
        self.channel = SimpleNamespace(id=400, mention='<#400>', send=AsyncMock())
        self.cog = SimpleNamespace(db=self.db, rooms=SimpleNamespace(open=AsyncMock(return_value=self.channel)))
        self.manager = CatalogManager(self.cog, self.service)
        self.interaction = SimpleNamespace(id=900, guild_id=1, channel_id=100, guild=SimpleNamespace(id=1),
            user=SimpleNamespace(id=10, bot=False, mention='<@10>'), message=SimpleNamespace(id=300), data={'values':[self.entry]},
            response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_old_price_menu_redirects_to_sales_panel_without_creating_room(self):
        self.db.save_ticket_panel(1, 9, 'sales', 800, 200, 801)
        await self.manager.view.choose(self.interaction)
        self.cog.rooms.open.assert_not_awaited()
        self.assertIn('<#800>', self.interaction.followup.send.call_args.args[0])
        self.assertEqual(self.db.list_orders(1), [])

    async def test_wrong_channel_or_deleted_entry_does_not_open_ticket(self):
        self.interaction.channel_id = 101
        await self.manager.view.choose(self.interaction)
        self.cog.rooms.open.assert_not_awaited()
        self.interaction.channel_id = 100
        self.service.delete_entry(1, 9, self.section, self.entry)
        await self.manager.view.choose(self.interaction)
        self.cog.rooms.open.assert_not_awaited()

    async def test_inactive_fixed_product_cannot_open_purchase(self):
        self.db.add_product(1, 9, 'KEY', 'Fixed', '', 10000, 1)
        entry = self.service.save_entry(1, 9, self.section, {'title':'Fixed', 'kind':'product', 'sku':'KEY'})
        self.db.edit_product(1, 9, 'KEY', active=False)
        self.interaction.data = {'values':[entry]}
        await self.manager.view.choose(self.interaction)
        self.cog.rooms.open.assert_not_awaited()
        self.assertEqual(self.db.list_orders(1), [])

    async def test_stock_button_does_not_silently_switch_to_new_sku(self):
        self.db.add_product(1, 9, 'OLD', 'Old', '', 10000, 1)
        self.db.add_product(1, 9, 'NEW', 'New', '', 20000, 1)
        entry = self.service.save_entry(1, 9, self.section, {'title':'Fixed', 'kind':'product', 'sku':'OLD'})
        button = CatalogOrderButton(self.section, entry, 'OLD')
        self.assertLessEqual(len(button.item.custom_id), 100)
        modal = CatalogBuyModal(self.section, entry, 'OLD')
        self.service.save_entry(1, 9, self.section, {'title':'Fixed', 'kind':'product', 'sku':'NEW'}, entry)
        self.interaction.client = SimpleNamespace(get_cog=lambda name: SimpleNamespace(catalog=self.manager))
        await modal.on_submit(self.interaction)
        self.assertEqual(self.db.list_orders(1), [])
        self.assertIn('đổi sang sản phẩm', self.interaction.followup.send.call_args.args[0])

    async def test_price_stock_and_restock_update_published_message_only(self):
        self.db.add_product(1, 9, 'KEY', 'Fixed', '', 10000, 1)
        item = self.service.save_entry(1, 9, self.section, {'title':'Fixed', 'kind':'product', 'sku':'KEY'})
        section = self.service.section(1, self.section)
        self.service.published(1, self.section, 100, 300, section['revision'], section)
        self.service.save_entry(1, 9, self.section, {'title':'Draft', 'kind':'inquiry'})
        bot = Mock()
        message = bot.get_partial_messageable.return_value.get_partial_message.return_value
        message.edit = AsyncMock()
        self.db.edit_product(1, 9, 'KEY', price=24000)
        order = self.db.reserve(1, 10, 'KEY', 1, 'manual')
        await self.manager.sync_panels(bot)
        bot.get_partial_messageable.return_value.get_partial_message.assert_called_with(300)
        kwargs = message.edit.call_args.kwargs
        self.assertIn('24.000', kwargs['embed'].fields[1].value)
        self.assertIn('Hết hàng', kwargs['embed'].fields[1].value)
        self.assertIsNone(kwargs['view'])
        self.assertNotIn('Draft', [field.name for field in kwargs['embed'].fields])
        await self.manager.sync_panels(bot)
        message.edit.assert_awaited_once()
        self.db.manual_cancel(order['code'], 1, 10)
        await self.manager.sync_panels(bot)
        self.assertIsNone(message.edit.call_args.kwargs['view'])
        self.assertIn('Còn 1', message.edit.call_args.kwargs['embed'].fields[1].value)
        self.db.save_ticket_panel(1, 9, 'sales', 900, 200, 901)
        await self.manager.sync_panels(bot)
        self.assertIn('<#900>', message.edit.call_args.kwargs['embed'].fields[-1].value)

    async def test_legacy_panel_update_and_retry(self):
        self.service.track_storefront(1, 100, 301, {'page':1, 'rows':[], 'ticket_enabled':False})
        self.db.add_product(1, 9, 'KEY', 'Fixed', '', 10000, 1)
        bot = Mock()
        message = bot.get_partial_messageable.return_value.get_partial_message.return_value
        message.edit = AsyncMock(side_effect=[RuntimeError('offline'), None])
        with self.assertLogs('catalog_discord', level='ERROR'):
            await self.manager.sync_panels(bot)
        await self.manager.sync_panels(bot)
        self.assertEqual(message.edit.await_count, 2)
        self.assertEqual(self.service.pending_panels(), [])
