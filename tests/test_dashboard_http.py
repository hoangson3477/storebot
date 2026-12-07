from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from aiohttp import CookieJar
from aiohttp.test_utils import TestClient, TestServer

from catalog_service import CatalogService
from community_service import CommunityService
from dashboard import Dashboard
from order_service import OrderService
from store_db import StoreDB


class DashboardHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = StoreDB(Path(self.temp.name) / 'test.db')
        self.db.init_tickets()
        service = CatalogService(self.db)
        service.initialize()
        community = CommunityService(self.db)
        community.initialize()
        self.order_service = OrderService(self.db)
        self.order_service.initialize()
        self.member = SimpleNamespace(id=9, display_name='Admin', guild_permissions=discord.Permissions(administrator=True))
        self.channel, self.category = Mock(spec=discord.TextChannel), Mock(spec=discord.CategoryChannel)
        self.channel.id, self.channel.name = 5001, 'acc-lienquan'
        self.category.id, self.category.name = 6001, 'Tickets'
        self.guild = SimpleNamespace(id=1, me=self.member, name='KO Store', channels=[self.channel, self.category],
            fetch_member=AsyncMock(return_value=self.member),
            fetch_channels=AsyncMock(return_value=[self.channel, self.category]), fetch_roles=AsyncMock(return_value=[]),
            fetch_channel=AsyncMock(return_value=self.channel))
        bot = SimpleNamespace(user=SimpleNamespace(id=99), is_ready=lambda:True,
                              get_guild=lambda guild: self.guild if guild == 1 else None)
        store = SimpleNamespace(db=self.db, rooms=SimpleNamespace(category=AsyncMock(return_value=(self.category, None, self.member))))
        with patch.dict('os.environ', {'WEB_ENABLED':'false', 'WEB_ALLOW_PUBLIC_HTTP':'false', 'WEB_PUBLIC_URL':'http://localhost:8080'}):
            self.dashboard = Dashboard(bot, store, SimpleNamespace(service=community), service,
                                       orders=SimpleNamespace(service=self.order_service, refresh_queue=AsyncMock()))
        self.client = TestClient(TestServer(self.dashboard.application()), cookie_jar=CookieJar(unsafe=True))
        await self.client.start_server()
        self.dashboard.origin = str(self.client.make_url('/')).rstrip('/')

    async def asyncTearDown(self):
        await self.client.close()
        self.temp.cleanup()

    async def login(self):
        code = self.dashboard.auth.issue(1, 9)
        response = await self.client.post('/api/login', json={'code':code}, headers={'Origin':self.dashboard.origin})
        self.assertEqual(response.status, 200, await response.text())
        state = await (await self.client.get('/api/state')).json()
        return {'Origin':self.dashboard.origin, 'X-CSRF-Token':state['csrf']}

    async def test_anonymous_cannot_read_configuration(self):
        response = await self.client.get('/api/state')
        self.assertEqual(response.status, 401)

    async def test_login_sets_http_only_cookie_and_csrf_is_required(self):
        headers = await self.login()
        cookie = next(iter(self.client.session.cookie_jar))
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Strict')
        response = await self.client.post('/api/sections', json={}, headers={'Origin':self.dashboard.origin})
        self.assertEqual(response.status, 403)
        response = await self.client.post('/api/sections', json={}, headers={**headers, 'Origin':'https://attacker.invalid'})
        self.assertEqual(response.status, 403)

    async def test_removed_administrator_is_blocked_on_next_request(self):
        await self.login()
        self.member.guild_permissions = discord.Permissions.none()
        response = await self.client.get('/api/state')
        self.assertEqual(response.status, 403)

    async def test_https_cookie_is_secure_and_login_with_removed_permission_leaves_no_session(self):
        self.dashboard.origin = 'https://shop.example'
        code = self.dashboard.auth.issue(1, 9)
        response = await self.client.post('/api/login', json={'code':code}, headers={'Origin':self.dashboard.origin})
        self.assertEqual(response.status, 200)
        self.assertTrue(response.cookies['manageandstore_session']['secure'])
        self.dashboard.auth.sessions.clear()
        self.member.guild_permissions = discord.Permissions.none()
        code = self.dashboard.auth.issue(1, 9)
        response = await self.client.post('/api/login', json={'code':code}, headers={'Origin':self.dashboard.origin})
        self.assertEqual(response.status, 403)
        self.assertEqual(self.dashboard.auth.sessions, {})

    async def test_section_and_range_entry_can_be_managed_without_discord_order(self):
        headers = await self.login()
        response = await self.client.post('/api/sections', json={
            'name':'Acc Liên Quân', 'channel_id':'5001', 'category_id':'6001'}, headers=headers)
        self.assertEqual(response.status, 200, await response.text())
        section = (await response.json())['id']
        response = await self.client.post(f'/api/sections/{section}/entries', json={
            'title':'Acc reg', 'kind':'inquiry', 'price_min':35000, 'price_max':90000}, headers=headers)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(self.db.list_orders(1), [])
        state = await (await self.client.get('/api/state')).json()
        self.assertEqual(state['sections'][0]['entries'][0]['price_min'], 35000)
        self.assertEqual(state['sections'][0]['channel_id'], '5001')

    async def test_foreign_server_section_cannot_be_deleted(self):
        section = self.dashboard.catalog.service.save_section(2, 9, {'name':'Private', 'channel_id':5001, 'category_id':6001})
        headers = await self.login()
        response = await self.client.delete('/api/sections/' + section, headers=headers)
        self.assertEqual(response.status, 400)
        self.assertEqual(self.dashboard.catalog.service.section(2, section)['name'], 'Private')

    async def test_public_http_login_is_refused_without_consuming_code(self):
        self.dashboard.origin = 'http://163.227.231.102:25051'
        code = self.dashboard.auth.issue(1, 9)
        response = await self.client.post('/api/login', json={'code':code}, headers={'Origin':self.dashboard.origin})
        self.assertEqual(response.status, 403)
        self.assertIn(self.dashboard.auth.digest(code), self.dashboard.auth.codes)

    async def test_public_http_opt_in_allows_authenticated_requests(self):
        self.dashboard.origin = 'http://163.227.231.102:25051'
        self.dashboard.allow_public_http = True
        headers = await self.login()
        response = await self.client.post('/api/logout', json={}, headers=headers)
        self.assertEqual(response.status, 200)

    async def test_order_pages_claim_complete_and_order_channels(self):
        headers = await self.login()
        created = []
        for idx in range(11):
            order = self.order_service.create_order(1, 5001, buyer_id=10 + idx, seller_id=9, title=f'Order {idx}')
            self.order_service.set_amount(1, order['code'], 9, 45000)
            created.append(order)
        first = await (await self.client.get('/api/orders?page=1')).json()
        last = await (await self.client.get('/api/orders?page=2')).json()
        self.assertEqual((first['total'], len(first['items']), len(last['items'])), (11, 10, 1))
        code = created[0]['code']
        self.assertEqual((await self.client.post(f'/api/orders/{code}/claim', headers=headers, json={})).status, 200)
        self.assertEqual(self.order_service.get_order(1, code)['status'], 'claimed')
        self.assertEqual((await self.client.post(f'/api/orders/{code}/complete', headers=headers, json={})).status, 200)
        self.assertEqual(self.order_service.get_order(1, code)['status'], 'completed')
        self.assertEqual((await self.client.get('/api/orders?page=0')).status, 400)
        cfg_res = await self.client.post('/api/order-channels', headers=headers,
                                         json={'queue_channel_id': '5001', 'feedback_channel_id': '5001'})
        self.assertEqual(cfg_res.status, 200)
        self.assertEqual(self.order_service.config(1)['queue_channel_id'], 5001)

    async def test_logout_revokes_session(self):
        headers = await self.login()
        self.assertEqual((await self.client.post('/api/logout', json={}, headers=headers)).status, 200)
        self.assertEqual((await self.client.get('/api/state')).status, 401)

    async def test_security_headers_and_static_assets_are_available(self):
        response = await self.client.get('/')
        self.assertEqual(response.status, 200)
        self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])
        self.assertIn('storebot', await response.text())
        self.assertEqual((await self.client.get('/static/app.js')).status, 200)

    async def test_state_falls_back_to_cached_channels_on_invalid_data(self):
        await self.login()
        self.guild.fetch_channels = AsyncMock(
            side_effect=discord.InvalidData('Unknown channel type 20 for channel ID 1578958684623601701.'))
        response = await self.client.get('/api/state')
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertEqual(data['channels'], [{'id': '5001', 'name': 'acc-lienquan'}])
        self.assertEqual(data['categories'], [{'id': '6001', 'name': 'Tickets'}])
