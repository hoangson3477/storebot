from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

import discord

from community import Community
from community_service import DEFAULT_WELCOME


class CommunityEventTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = Mock()
        self.service.settings.return_value = {
            'auto_role_ids': [20], 'welcome_enabled': 1, 'welcome_channel_id': 10,
            'welcome_message': DEFAULT_WELCOME}
        self.cog = Community(SimpleNamespace(user=SimpleNamespace(id=99)), self.service)
        self.cog.apply_roles = AsyncMock()
        self.cog.send_welcome = AsyncMock()
        self.member = SimpleNamespace(id=11, bot=False, pending=False, guild=SimpleNamespace(id=1))

    async def test_join_sends_welcome_even_when_role_assignment_fails(self):
        self.cog.apply_roles.side_effect = RuntimeError('role assignment failed')
        await self.cog.on_member_join(self.member)
        self.cog.send_welcome.assert_awaited_once()

    async def test_bot_join_is_ignored(self):
        self.member.bot = True
        await self.cog.on_member_join(self.member)
        self.service.settings.assert_not_called()

    async def test_disabled_welcome_still_assigns_roles(self):
        self.service.settings.return_value['welcome_enabled'] = 0
        await self.cog.on_member_join(self.member)
        self.cog.apply_roles.assert_awaited_once()
        self.cog.send_welcome.assert_not_awaited()

    async def test_one_failed_role_does_not_prevent_other_roles(self):
        from test_community import FakeRole
        first, second = FakeRole(1, role_id=20), FakeRole(2, role_id=21)
        self.member.guild.owner_id = 100
        self.member.guild.me = SimpleNamespace(top_role=FakeRole(10),
            guild_permissions=discord.Permissions(manage_roles=True))
        self.member.guild.get_role = {20: first, 21: second}.get
        self.member.roles = []
        error = discord.Forbidden(SimpleNamespace(status=403, reason='Forbidden'),
                                  {'code': 50013, 'message': 'Missing Permissions'})
        self.member.add_roles = AsyncMock(side_effect=[error, None])
        await Community.apply_roles(self.cog, self.member, [20, 21])
        self.assertEqual(self.member.add_roles.await_count, 2)
        self.assertTrue(all(call.kwargs['atomic'] for call in self.member.add_roles.call_args_list))

    async def test_screening_completion_only_assigns_roles_not_second_welcome(self):
        before = SimpleNamespace(pending=True)
        await self.cog.on_member_update(before, self.member)
        self.cog.apply_roles.assert_awaited_once()
        self.cog.send_welcome.assert_not_awaited()

    async def test_pending_member_is_not_given_role(self):
        self.member.pending = True
        await Community.apply_roles(self.cog, self.member, [20])
        self.service.settings.assert_not_called()

    async def test_welcome_only_mentions_the_new_member(self):
        channel = SimpleNamespace(id=10, send=AsyncMock())
        self.cog.welcome_channel = AsyncMock(return_value=channel)
        self.member.mention = '<@11>'
        self.member.display_name = '@everyone'
        self.member.guild.name = '@everyone'
        self.member.guild.member_count = 12
        cfg = {'welcome_channel_id': 10, 'welcome_message': '@everyone {member} {username} {server}'}
        await Community.send_welcome(self.cog, self.member, cfg)
        mentions = channel.send.call_args.kwargs['allowed_mentions']
        self.assertFalse(mentions.everyone)
        self.assertFalse(mentions.roles)
        self.assertEqual(mentions.users, [self.member])

    async def test_non_admin_cannot_change_configuration(self):
        ctx = SimpleNamespace(guild=SimpleNamespace(id=1),
                              author=SimpleNamespace(guild_permissions=discord.Permissions.none()))
        from discord.ext import commands
        with self.assertRaises(commands.MissingPermissions):
            await self.cog.cog_check(ctx)
