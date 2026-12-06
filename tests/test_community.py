from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import discord

from community import Community
from community_service import CommunityService, DEFAULT_WELCOME, render_welcome, validate_autorole, validate_template
from help_content import build_help
from store_db import StoreDB, StoreError


class CommunityStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'store.db'
        self.db = StoreDB(self.path)
        self.service = CommunityService(self.db)
        self.service.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def test_welcome_and_roles_survive_restart_and_disable_retains_template(self):
        self.service.set_welcome(1, 99, 10, 'Chào {member}!')
        self.service.add_role(1, 99, 20)
        reopened = CommunityService(StoreDB(self.path))
        reopened.initialize()
        self.assertEqual(reopened.settings(1)['auto_role_ids'], [20])
        self.assertEqual(reopened.settings(1)['welcome_channel_id'], 10)
        reopened.disable_welcome(1, 99)
        cfg = reopened.settings(1)
        self.assertEqual(cfg['welcome_enabled'], 0)
        self.assertEqual(cfg['welcome_message'], 'Chào {member}!')
        self.assertEqual(cfg['auto_role_ids'], [20])

    def test_server_isolation_and_clear_does_not_touch_welcome_or_other_server(self):
        self.service.add_role(1, 99, 20)
        self.service.add_role(2, 99, 30)
        self.service.set_welcome(1, 99, 10, DEFAULT_WELCOME)
        self.service.clear_roles(1, 99)
        self.assertEqual(self.service.settings(1)['auto_role_ids'], [])
        self.assertEqual(self.service.settings(2)['auto_role_ids'], [30])
        self.assertEqual(self.service.settings(1)['welcome_enabled'], 1)
        self.service.remove_role(1, 99, 30)
        self.assertEqual(self.service.settings(2)['auto_role_ids'], [30])

    def test_duplicate_role_is_idempotent_even_with_concurrent_calls(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.service.add_role(1, 99, 20), range(4)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(self.service.settings(1)['auto_role_ids'], [20])

    def test_role_limit_and_removal(self):
        for role in range(10):
            self.service.add_role(1, 99, role + 100)
        with self.assertRaises(StoreError):
            self.service.add_role(1, 99, 999)
        self.assertTrue(self.service.remove_role(1, 99, 100))
        self.service.add_role(1, 99, 999)
        self.assertEqual(len(self.service.settings(1)['auto_role_ids']), 10)

    def test_invalid_template_does_not_change_settings(self):
        with self.assertRaises(StoreError):
            self.service.set_welcome(1, 99, 10, '{member.secret}')
        self.assertEqual(self.service.settings(1)['welcome_enabled'], 0)

    def test_configuration_writes_have_audit_without_template_text(self):
        self.service.set_welcome(1, 99, 10, 'PRIVATE-CONTENT {member}')
        self.service.add_role(1, 99, 20)
        with self.db.connect() as db:
            rows = [dict(row) for row in db.execute('SELECT * FROM audit')]
        self.assertEqual({row['action'] for row in rows}, {'welcome_configure', 'autorole_add'})
        self.assertNotIn('PRIVATE-CONTENT', str(rows))

    def test_replace_roles_is_scoped_and_validated_before_deleting(self):
        self.service.add_role(1, 99, 20)
        self.service.add_role(2, 99, 30)
        with self.assertRaises(StoreError):
            self.service.replace_roles(1, 99, [0])
        self.assertEqual(self.service.settings(1)['auto_role_ids'], [20])
        self.service.replace_roles(1, 99, [40, 40, 50])
        self.assertEqual(self.service.settings(1)['auto_role_ids'], [40, 50])
        self.assertEqual(self.service.settings(2)['auto_role_ids'], [30])


class TemplateTests(unittest.TestCase):
    def test_valid_template_and_escaped_braces(self):
        text = render_welcome('Chào {member}: {username} | {server} | {count} {{ok}}',
                              member='<@10>', username='User', server='Guild', count=12)
        self.assertEqual(text, 'Chào <@10>: User | Guild | 12 {ok}')

    def test_unknown_attributes_formatting_and_unbalanced_braces_are_rejected(self):
        for text in ('{member.__class__}', '{member[0]}', '{username!r}', '{count:>10}', '{unknown}', '{', '{}', ' '):
            with self.subTest(text=text), self.assertRaises(StoreError):
                validate_template(text)

    def test_user_names_are_not_reinterpreted_as_templates_and_length_is_bounded(self):
        text = render_welcome('{username}', member='<@10>', username='{member.__class__}', server='S', count=1)
        self.assertEqual(text, '{member.__class__}')
        text = render_welcome('{server}' * 100, member='<@10>', username='U', server='A' * 100, count=1)
        self.assertEqual(len(text), 2000)


class FakeRole:
    def __init__(self, position, *, role_id=20, guild_id=1, managed=False, default=False, **permissions):
        self.position = position
        self.id = role_id
        self.guild = SimpleNamespace(id=guild_id)
        self.managed, self.default = managed, default
        self.permissions = discord.Permissions(**permissions)

    def is_default(self):
        return self.default

    def __ge__(self, other):
        return self.position >= other.position


class AutoRolePolicyTests(unittest.TestCase):
    def setUp(self):
        self.guild = SimpleNamespace(id=1, owner_id=99)
        self.bot = SimpleNamespace(top_role=FakeRole(10), guild_permissions=discord.Permissions(manage_roles=True))
        self.actor = SimpleNamespace(id=50, top_role=FakeRole(5))

    def test_ordinary_role_below_bot_and_admin_is_allowed(self):
        validate_autorole(self.guild, FakeRole(1), self.bot, self.actor)

    def test_everyone_managed_privileged_and_foreign_roles_are_rejected(self):
        for role in (FakeRole(1, default=True), FakeRole(1, managed=True), FakeRole(1, administrator=True),
                     FakeRole(1, manage_roles=True), FakeRole(1, moderate_members=True), FakeRole(1, guild_id=2),
                     FakeRole(1, manage_messages=True), FakeRole(1, mention_everyone=True)):
            with self.assertRaises(StoreError):
                validate_autorole(self.guild, role, self.bot, self.actor)

    def test_hierarchy_is_checked_and_owner_does_not_bypass_bot_hierarchy(self):
        with self.assertRaises(StoreError):
            validate_autorole(self.guild, FakeRole(6), self.bot, self.actor)
        owner = SimpleNamespace(id=99, top_role=FakeRole(5))
        validate_autorole(self.guild, FakeRole(6), self.bot, owner)
        with self.assertRaises(StoreError):
            validate_autorole(self.guild, FakeRole(10), self.bot, owner)

    def test_bot_manage_roles_is_required(self):
        self.bot.guild_permissions = discord.Permissions.none()
        with self.assertRaises(StoreError):
            validate_autorole(self.guild, FakeRole(1), self.bot)

    def test_slash_groups_and_help_fit_discord_limits(self):
        from discord.ext import commands
        bot = commands.Bot(command_prefix='!', intents=discord.Intents.default())
        for group in (Community.autorole, Community.welcome):
            data = group.app_command.to_dict(bot.tree)
            self.assertLessEqual(len(data['options']), 25)
            self.assertEqual(int(data['default_member_permissions']), discord.Permissions(administrator=True).value)
        for topic in ('all', 'community', 'store'):
            embed = build_help(topic)
            self.assertLessEqual(len(embed), 6000)
            self.assertTrue(all(len(field.value) <= 1024 for field in embed.fields))
