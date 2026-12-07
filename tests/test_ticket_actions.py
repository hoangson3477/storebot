from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

import discord

from store_db import StoreError
from store_tickets import TicketManager


class TicketActionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = Mock()
        self.db.ticket.return_value = {"order_code": 1000000000001, "guild_id": 1,
                                       "channel_id": 100, "buyer_id": 10, "closed": 0}
        self.db.order.return_value = {"code": 1000000000001, "status": "pending", "provider": "manual", "description": "ABC234"}
        self.cog = SimpleNamespace(db=self.db, staff=AsyncMock(return_value=False),
                                   bot=SimpleNamespace(user=SimpleNamespace(id=99)))
        self.manager = TicketManager(self.cog)
        self.manager.check_private = AsyncMock()
        self.guild = SimpleNamespace(id=1)
        self.channel = SimpleNamespace(id=100, send=AsyncMock(), set_permissions=AsyncMock())
        self.interaction = SimpleNamespace(id=12345, guild=self.guild, guild_id=1, channel=self.channel,
            channel_id=100, user=SimpleNamespace(id=10),
            response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))

    async def test_reported_transfer_never_marks_paid_and_has_cooldown(self):
        await self.manager.controls.run(self.interaction, "sent")
        self.channel.send.assert_awaited_once()
        self.db.report_transfer.assert_called_once_with(1000000000001, 1, 10)
        self.db.manual_paid.assert_not_called()
        self.db.advance.assert_not_called()
        await self.manager.controls.run(self.interaction, "sent")
        self.channel.send.assert_awaited_once()

    async def test_other_buyer_cannot_use_ticket_controls(self):
        self.interaction.user.id = 11
        with self.assertRaises(StoreError):
            await self.manager.current(self.interaction)
        self.manager.check_private.assert_not_awaited()

    async def test_buyer_cannot_close_ticket(self):
        await self.manager.controls.run(self.interaction, "close")
        self.db.close_ticket.assert_not_called()
        self.channel.set_permissions.assert_not_awaited()

    async def test_close_pending_ticket_does_not_change_permissions_or_stock(self):
        with self.assertRaises(StoreError):
            await self.manager.close(self.guild, self.channel, 99)
        self.channel.set_permissions.assert_not_awaited()
        self.db.close_ticket.assert_not_called()
        self.db.manual_cancel.assert_not_called()

    async def test_close_ticket_sends_html_transcript_and_deletes_channel(self):
        self.db.ticket.return_value = {"order_code": None, "guild_id": 1, "channel_id": 100, "buyer_id": 10, "closed": 0}
        self.db.settings.return_value = {"log_channel_id": 555, "staff_role_id": 50}
        log_channel = Mock(spec=discord.TextChannel)
        log_channel.send = AsyncMock()
        buyer = SimpleNamespace(display_name="Buyer", id=10)
        closer = SimpleNamespace(display_name="Seller", id=99)
        self.guild = SimpleNamespace(
            id=1,
            name="Test Shop",
            fetch_channel=AsyncMock(return_value=log_channel),
            fetch_member=AsyncMock(side_effect=[buyer, closer]),
        )

        async def fake_history(**kwargs):
            yield SimpleNamespace(
                author=SimpleNamespace(display_name="Buyer", id=10, bot=False),
                created_at=datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc),
                content="cho minh mua nicho 3m",
                attachments=[],
                embeds=[],
            )

        self.channel = SimpleNamespace(
            id=100,
            name="order-nicho-3m",
            history=fake_history,
            delete=AsyncMock(),
        )
        await self.manager.close(self.guild, self.channel, 99)
        log_channel.send.assert_awaited_once()
        sent_file = log_channel.send.call_args.kwargs["file"]
        self.assertEqual(sent_file.filename, "transcript-order-nicho-3m.html")
        self.assertIn(b"cho minh mua nicho 3m", sent_file.fp.read())
        self.db.close_ticket.assert_called_once_with(1, 100, 99)
        self.channel.delete.assert_awaited_once()
