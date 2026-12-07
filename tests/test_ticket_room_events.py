from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

import discord

from store import Store
from store_db import StoreDB, StoreError
from store_tickets import TicketManager
from ticket_rooms import RoomManager


class TicketRoomEventTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = StoreDB(Path(self.temp.name) / 'test.db')
        self.db.init_tickets()
        self.db.add_product(1, 99, 'KEY', 'Game', '', 10000, 5)
        self.me, self.staff, self.buyer = (Mock(spec=discord.Member), Mock(spec=discord.Role), Mock(spec=discord.Member))
        self.buyer.id, self.buyer.mention = 10, '<@10>'
        self.guild = SimpleNamespace(id=1, default_role=Mock(spec=discord.Role),
            fetch_member=AsyncMock(return_value=self.buyer), create_text_channel=AsyncMock(), fetch_channel=AsyncMock())
        self.channel = SimpleNamespace(id=100, mention='<#100>', send=AsyncMock(), delete=AsyncMock())
        self.guild.create_text_channel.return_value = self.channel
        self.guild.fetch_channel.return_value = self.channel
        self.cog = SimpleNamespace(db=self.db, bot=SimpleNamespace(user=SimpleNamespace(id=99)),
            tickets=SimpleNamespace(check_private=AsyncMock(), controls=discord.ui.View(timeout=None)))
        self.manager = RoomManager(self.cog)
        self.manager.category = AsyncMock(return_value=(SimpleNamespace(id=20), self.staff, self.me))
        self.cfg = {'category_id': 20, 'channel_id': 30, 'message_id': 40}

    async def asyncTearDown(self):
        self.temp.cleanup()

    async def test_panel_opens_new_channel_before_any_order_and_reuses_it(self):
        first = await self.manager.open(self.guild, self.buyer, 'sales', self.cfg)
        second = await self.manager.open(self.guild, self.buyer, 'sales', self.cfg)
        self.assertIs(first, second)
        self.assertIn("manageandstore:room:close:v1", [button.custom_id for button in self.channel.send.call_args.kwargs["view"].children])
        self.guild.create_text_channel.assert_awaited_once()
        self.assertEqual(self.db.list_orders(1), [])
        self.assertEqual(self.db.products(1)[0]['stock'], 5)

    async def test_registration_failure_removes_orphan_channel(self):
        self.channel.send.side_effect = RuntimeError('send failed')
        with self.assertRaises(RuntimeError):
            await self.manager.open(self.guild, self.buyer, 'sales', self.cfg)
        self.channel.delete.assert_awaited_once()
        self.assertIsNone(self.db.open_room(1, 10, 'sales'))

    async def test_new_order_uses_existing_sales_channel_instead_of_creating_second_channel(self):
        self.db.register_room(1, 10, 'sales', 100)
        order = self.db.reserve(1, 10, 'KEY', 1, 'manual')
        self.cog.staff = AsyncMock(return_value=True)
        manager = TicketManager(self.cog)
        manager.check_private = AsyncMock()
        manager.welcome = AsyncMock()
        actual = await manager.open(self.guild, order)
        self.assertEqual(actual.id, 100)
        self.guild.create_text_channel.assert_not_awaited()
        self.assertEqual(self.db.ticket(1, code=order['code'])['channel_id'], 100)
        manager.welcome.assert_awaited_once()

    async def test_warranty_or_other_customers_ticket_cannot_reserve_stock(self):
        self.db.register_room(1, 10, 'warranty', 100)
        cog = SimpleNamespace(db=self.db)
        with self.assertRaises(StoreError):
            await Store.place_order(cog, 1, 10, 'KEY', 1, channel=100)
        with self.assertRaises(StoreError):
            await Store.place_order(cog, 1, 11, 'KEY', 1, channel=100)
        self.assertEqual(self.db.list_orders(1), [])
        self.assertEqual(self.db.products(1)[0]['stock'], 5)

    async def test_stale_panel_is_rejected_without_creating_channel(self):
        self.db.save_ticket_panel(1, 99, 'sales', 30, 20, 40)
        interaction = SimpleNamespace(id=123, guild=self.guild, guild_id=1, user=self.buyer,
            channel_id=30, message=SimpleNamespace(id=41), response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()))
        self.buyer.bot = False
        await self.manager.panels['sales'].open(interaction)
        self.guild.create_text_channel.assert_not_awaited()
        self.assertIn('Panel', interaction.followup.send.call_args.args[0])

    async def test_publish_without_parameters_updates_saved_panel(self):
        self.db.save_ticket_panel(1, 99, 'sales', 30, 20, 40)
        message = SimpleNamespace(id=40, edit=AsyncMock())
        channel = Mock(spec=discord.TextChannel)
        channel.id = 30
        channel.fetch_message = AsyncMock(return_value=message)
        channel.send = AsyncMock()
        channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True,
                                                               embed_links=True, read_message_history=True)
        self.guild.fetch_channel.return_value = channel
        ctx = SimpleNamespace(guild=self.guild, author=SimpleNamespace(id=99))
        await self.manager.publish(ctx, 'sales')
        message.edit.assert_awaited_once()
        channel.send.assert_not_awaited()
        self.manager.category.assert_awaited_once_with(self.guild, 20)
