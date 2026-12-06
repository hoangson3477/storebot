import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from store_db import StoreError

try:
    import discord
    from discord.ext import commands
    from store import Store, order_embed, payment_message
    AVAILABLE = True
except ImportError:
    AVAILABLE = False


@unittest.skipUnless(AVAILABLE, "Install requirements.txt for Discord command tests")
class StoreCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"DATABASE_URL": "", "STORE_BACKEND": "sqlite", "PAYMENT_PROVIDER": "manual", "STORE_DB_PATH": str(Path(self.temp.name) / "test.db")})
        self.env.start()
        self.bank_env = patch.dict(os.environ, {"BANK_BIN": "970436", "BANK_ACCOUNT": "123456789", "BANK_ACCOUNT_NAME": "TEST STORE"})
        self.bank_env.start()
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        await self.bot.__aenter__()
        await self.bot.load_extension("store")
        self.store = self.bot.get_cog("Store")
        self.store.db.add_product(1, 9, "TEST", "Test", "", 10000, 5)

    async def asyncTearDown(self):
        await self.bot.close()
        self.env.stop()
        self.bank_env.stop()
        self.temp.cleanup()

    async def test_slash_commands_register_without_connecting_discord(self):
        command = self.bot.tree.get_command("store")
        names = {c.name for c in command.commands}
        self.assertTrue({"buy", "products", "panel", "configure", "order", "payment", "complete",
                         "ticketsetup", "ticket", "ticketclose", "ticketpanel"} <= names)
        payload = command.to_dict(self.bot.tree)
        self.assertEqual(payload["name"], "store")
        self.assertLessEqual(len(payload["options"]), 25)

    async def test_staff_help_registered_and_restricted(self):
        command = self.bot.get_command("staff help")
        ctx = SimpleNamespace(guild=SimpleNamespace(id=1), author=SimpleNamespace(id=9), send=AsyncMock())
        with patch.object(self.store, "staff", new=AsyncMock(return_value=False)):
            with self.assertRaises(StoreError):
                await command(ctx)
        ctx.send.assert_not_awaited()
        with patch.object(self.store, "staff", new=AsyncMock(return_value=True)):
            await command(ctx)
        embed = ctx.send.call_args.kwargs["embed"]
        self.assertLessEqual(len(embed), 6000)
        for field in embed.fields:
            self.assertLessEqual(len(field.value), 1024)
        self.assertIn("!store paid", embed.fields[1].value)

    async def test_buyer_cannot_read_other_buyers_order(self):
        order = self.store.db.reserve(1, 10, "TEST", 1, "manual")
        ctx = SimpleNamespace(guild=SimpleNamespace(id=1), author=SimpleNamespace(id=11))
        with patch.object(self.store, "staff", new=AsyncMock(return_value=False)):
            with self.assertRaises(StoreError):
                await self.store.owned_order(ctx, str(order["code"]))

    async def test_other_server_cannot_read_order_even_as_staff(self):
        order = self.store.db.reserve(1, 10, "TEST", 1, "manual")
        ctx = SimpleNamespace(guild=SimpleNamespace(id=2), author=SimpleNamespace(id=10))
        with self.assertRaises(StoreError):
            await self.store.owned_order(ctx, str(order["code"]))

    async def test_manual_order_returns_bank_qr_without_claiming_payment(self):
        self.store.db.save_ticket_panel(1, 9, "sales", 500, 600, 700)
        with self.assertRaisesRegex(StoreError, "<#500>"):
            await self.store.place_order(1, 10, "TEST", 1, channel=500)
        self.assertEqual(self.store.db.list_orders(1), [])
        self.store.db.register_room(1, 10, "sales", 501)
        order, warning = await self.store.place_order(1, 10, "TEST", 1, channel=501)
        message = payment_message(order)
        self.assertTrue(message["file"].fp.read(8).startswith(b"\x89PNG"))
        self.assertNotIn("view", message)
        self.assertEqual(message["embed"].image.url, "attachment://payment-qr.png")
        self.assertNotIn("file", payment_message(dict(order, status="review")))
        self.assertNotIn("file", payment_message(dict(order, expires_at=1)))
        self.assertEqual(order["status"], "pending")
        self.assertTrue(warning)


if __name__ == "__main__":
    unittest.main()
