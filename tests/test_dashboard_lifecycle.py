import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import discord
from discord.ext import commands


class DashboardLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_extensions_share_database_and_register_dashboard_without_opening_web_port(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, {'DATABASE_URL':'', 'STORE_BACKEND':'sqlite', 'PAYMENT_PROVIDER':'manual',
                    'STORE_DB_PATH':str(Path(temp) / 'test.db'), 'WEB_ENABLED':'false', 'WEB_PUBLIC_URL':'http://localhost:8080'}):
                bot = commands.Bot(command_prefix='!', intents=discord.Intents.default())
                await bot.__aenter__()
                try:
                    for name in ('store', 'order_workflow', 'community', 'dashboard'):
                        await bot.load_extension(name)
                    dashboard = bot.get_cog('Dashboard')
                    self.assertIs(dashboard.catalog.service.db, bot.get_cog('Store').db)
                    self.assertIsNone(dashboard.runner)
                    self.assertIsNotNone(bot.tree.get_command('dashboard'))
                    for command in bot.tree.get_commands():
                        command.to_dict(bot.tree)
                    await bot.unload_extension('dashboard')
                    with patch.dict(os.environ, {'WEB_ENABLED':'true', 'WEB_PUBLIC_URL':'bad/url'}):
                        await bot.load_extension('dashboard')
                    self.assertIsNone(bot.get_cog('Dashboard').runner)
                    self.assertIsNone(bot.get_cog('Dashboard').origin)
                    self.assertIsNotNone(bot.get_cog('Store'))
                    self.assertGreater(len(bot.persistent_views), 0)
                    for name in ('dashboard', 'community', 'order_workflow', 'store'):
                        await bot.unload_extension(name)
                    self.assertEqual(bot.persistent_views, [])
                finally:
                    await bot.close()
