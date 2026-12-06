"""Self-hosted aiohttp admin dashboard, sharing the live bot and database."""
import asyncio
import logging
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
from urllib.parse import urlsplit

import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands, tasks

from catalog_service import CatalogService, text
from catalog_discord import CatalogManager, CatalogOrderButton
from community_service import validate_autorole, validate_template
from dashboard_auth import DashboardAuth, public_origin, secure_login_origin
from diagnostics import context, begin_command, discord_command, unwrap_error
from store_db import StoreError

log = logging.getLogger(__name__)
COOKIE = 'manageandstore_session'
STATIC = Path(__file__).parent / 'web'


def snowflake(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).isascii() or not str(value).isdigit():
        raise StoreError('ID Discord không hợp lệ.')
    value = int(value)
    if not 0 < value < 2 ** 63:
        raise StoreError('ID Discord không hợp lệ.')
    return value


def integer(value, label, minimum=0, maximum=1_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise StoreError(f'{label}: nhập số nguyên từ {minimum} đến {maximum}.')
    return value


def json_safe(value):
    # Discord snowflakes must remain strings in JavaScript (beyond Number.MAX_SAFE_INTEGER).
    if isinstance(value, dict):
        return {key: str(item) if key.endswith('_id') and type(item) is int else json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


async def fetch_guild_channels(guild):
    try:
        return await guild.fetch_channels()
    except discord.InvalidData as exc:
        log.warning('dashboard.fetch_channels_fallback guild=%s reason=%s', guild.id, exc)
        return list(guild.channels)


class Dashboard(commands.Cog):
    def __init__(self, bot, store, community, catalog, auth=None):
        self.bot, self.store, self.community = bot, store, community
        self.catalog = CatalogManager(store, catalog)
        self.auth = auth if auth is not None else DashboardAuth(db=store.db)
        try:
            self.origin = public_origin(os.getenv('WEB_PUBLIC_URL', 'http://localhost:8080'))
        except ValueError:
            self.origin = None
            log.error('dashboard.invalid_origin check WEB_PUBLIC_URL; expected http(s)://host[:port]')
        self.enabled = os.getenv('WEB_ENABLED', 'false').lower() == 'true'
        self.allow_public_http = os.getenv('WEB_ALLOW_PUBLIC_HTTP', 'false').lower() == 'true'
        self.runner = None

    @property
    def login_allowed(self):
        return self.origin is not None and (secure_login_origin(self.origin) or self.allow_public_http)

    async def cog_load(self):
        self.bot.add_view(self.catalog.view)
        self.bot.add_dynamic_items(CatalogOrderButton)
        if self.enabled and self.origin is not None:
            self.runner = web.AppRunner(self.application(), access_log=None)
            await self.runner.setup()
            try:
                port = int(os.getenv('WEB_PORT') or os.getenv('SERVER_PORT') or os.getenv('PORT') or '8080')
                await web.TCPSite(self.runner, os.getenv('WEB_HOST', '127.0.0.1'), port).start()
            except BaseException:
                await self.runner.cleanup()
                self.runner = None
                self.catalog.view.stop()
                self.bot.remove_dynamic_items(CatalogOrderButton)
                raise
            log.info('dashboard.started port=%s public_login_available=%s', port, self.login_allowed)
        else:
            log.info('dashboard.disabled catalog_buttons_active=true')

        self.refresh_panels.start()

    @tasks.loop(seconds=30)
    async def refresh_panels(self):
        if self.bot.is_ready():
            try:
                await self.catalog.sync_panels(self.bot)
            except Exception:
                log.exception('panel.refresh_failed')

    async def cog_unload(self):
        self.refresh_panels.cancel()
        self.catalog.view.stop()
        self.bot.remove_dynamic_items(CatalogOrderButton)
        if self.runner:
            await self.runner.cleanup()
        log.info('dashboard.stopped')

    @discord_command(commands.hybrid_command(name='dashboard', description='Lấy mã đăng nhập một lần vào web quản trị server'))
    @commands.guild_only()
    @commands.has_guild_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @commands.cooldown(1, 15, commands.BucketType.member)
    async def dashboard_command(self, ctx):
        if self.origin is None:
            return await ctx.send('WEB_PUBLIC_URL không hợp lệ. Ví dụ: http://163.227.231.102:25051. Sửa cấu hình rồi restart bot.', ephemeral=True)
        if not self.enabled:
            return await ctx.send('Bật WEB_ENABLED=true trên host rồi restart bot. Xem WEB_DASHBOARD.md để cấu hình.', ephemeral=True)
        if not self.login_allowed:
            return await ctx.send('Web đang dùng HTTP công khai nên chưa mở đăng nhập quản trị. Để dùng IP qua HTTP, đặt WEB_ALLOW_PUBLIC_HTTP=true rồi restart bot.', ephemeral=True)
        code = self.auth.issue(ctx.guild.id, ctx.author.id)
        message = (f'**Web quản trị:** {self.origin}\n**Mã đăng nhập một lần** (hết hạn sau 5 phút):\n`{code}`\n'
                   'Nhập mã trên web. Không gửi mã cho người khác; mã chỉ quản lý server hiện tại.')
        if ctx.interaction:
            await ctx.send(message, ephemeral=True, suppress_embeds=True)
        else:
            try:
                await ctx.author.send(message, suppress_embeds=True)
                await ctx.send('Đã gửi mã đăng nhập qua DM.', delete_after=15)
            except discord.Forbidden:
                self.auth.codes.pop(self.auth.digest(code), None)
                await ctx.send('Bật nhận DM hoặc dùng /dashboard để nhận mã riêng tư.')
        log.info('dashboard.login_code_issued guild=%s user=%s', ctx.guild.id, ctx.author.id)

    @dashboard_command.error
    async def dashboard_command_error(self, ctx, error):
        begin_command(ctx)
        error = unwrap_error(error)
        if isinstance(error, commands.NoPrivateMessage):
            message = 'Dùng /dashboard trong server bạn muốn quản lý.'
        elif isinstance(error, commands.MissingPermissions):
            message = 'Cần quyền Administrator để lấy mã đăng nhập quản trị server.'
        elif isinstance(error, commands.CommandOnCooldown):
            message = 'Chờ 15 giây trước khi lấy mã đăng nhập tiếp theo.'
        else:
            log.error('dashboard.command_failed', exc_info=(type(error), error, error.__traceback__))
            message = f'Chưa lấy được mã. Mã tra log: {ctx.log_reference}.'
        await ctx.send(message, ephemeral=True)

    def application(self):
        @web.middleware
        async def guard(request, handler):
            reference = secrets.token_hex(6)
            token = context.set(f'web_req={reference} route={request.path[:150]}')
            try:
                if request.path.startswith('/api/'):
                    if request.method not in ('GET', 'HEAD') and request.headers.get('Origin') != self.origin:
                        raise web.HTTPForbidden(reason='Origin không hợp lệ.')
                    if request.path != '/api/login':
                        session = await asyncio.to_thread(self.auth.get, request.cookies.get(COOKIE))
                        if not session:
                            raise web.HTTPUnauthorized(reason='Phiên đăng nhập đã hết hạn.')
                        if not self.login_allowed:
                            raise web.HTTPForbidden(reason='Đăng nhập công khai cần HTTPS.')
                        if request.method not in ('GET', 'HEAD') and not secrets.compare_digest(
                                request.headers.get('X-CSRF-Token', ''), session.csrf):
                            raise web.HTTPForbidden(reason='CSRF token không hợp lệ.')
                        guild, member = await self.principal(session)
                        request['session'], request['guild'], request['member'] = session, guild, member
                        context.set(f'web_req={reference} guild={guild.id} user={member.id} route={request.path[:150]}')
                response = await handler(request)
            except web.HTTPException as exc:
                response = web.json_response({'error': exc.reason, 'reference': reference}, status=exc.status)
            except StoreError as exc:
                log.warning('dashboard.rejected reason=%s', exc)
                response = web.json_response({'error': str(exc), 'reference': reference}, status=400)
            except discord.Forbidden:
                log.exception('dashboard.discord_forbidden')
                response = web.json_response({'error': 'Bot thiếu quyền Discord tại kênh/role đã chọn.', 'reference': reference}, status=403)
            except discord.NotFound:
                response = web.json_response({'error': 'Kênh, role hoặc tin nhắn không còn tồn tại.', 'reference': reference}, status=404)
            except Exception:
                log.exception('dashboard.request_failed')
                response = web.json_response({'error': 'Có lỗi xử lý. Dùng mã tra log để kiểm tra.', 'reference': reference}, status=500)
            finally:
                context.reset(token)
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.headers['Referrer-Policy'] = 'no-referrer'
            response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            return response

        app = web.Application(middlewares=[guard], client_max_size=64 * 1024)
        app.router.add_get('/', self.index)
        app.router.add_static('/static/', STATIC, show_index=False)
        app.router.add_post('/api/login', self.login)
        app.router.add_post('/api/logout', self.logout)
        app.router.add_get('/api/state', self.state)
        app.router.add_get('/api/products', self.products)
        app.router.add_post('/api/products', self.save_product)
        app.router.add_post('/api/sections', self.save_section)
        app.router.add_post('/api/sections/{section}', self.save_section)
        app.router.add_delete('/api/sections/{section}', self.delete_section)
        app.router.add_post('/api/sections/{section}/entries', self.save_entry)
        app.router.add_post('/api/sections/{section}/entries/{entry}', self.save_entry)
        app.router.add_delete('/api/sections/{section}/entries/{entry}', self.delete_entry)
        app.router.add_post('/api/sections/{section}/publish', self.publish)
        app.router.add_post('/api/settings', self.settings)
        app.router.add_post('/api/ticket-panel', self.ticket_panel)
        app.router.add_post('/api/welcome', self.welcome)
        app.router.add_post('/api/autoroles', self.autoroles)
        app.router.add_get('/api/orders', self.orders)
        app.router.add_post('/api/orders/{code}/{action}', self.order_action)
        return app

    async def principal(self, session):
        if not self.bot.is_ready():
            raise web.HTTPServiceUnavailable(reason='Bot đang kết nối lại Discord. Hãy thử sau.')
        guild = self.bot.get_guild(session.guild_id)
        if guild is None:
            raise web.HTTPForbidden(reason='Bot không còn trong server này.')
        try:
            member = await guild.fetch_member(session.user_id)
        except discord.NotFound:
            raise web.HTTPForbidden(reason='Bạn không còn là thành viên server này.') from None
        if not member.guild_permissions.administrator:
            raise web.HTTPForbidden(reason='Cần quyền Administrator trên server để quản trị web.')
        return guild, member

    async def body(self, request):
        if request.content_type != 'application/json':
            raise web.HTTPBadRequest(reason='Gửi nội dung JSON.')
        try:
            data = await request.json()
        except (ValueError, UnicodeError):
            raise web.HTTPBadRequest(reason='JSON không hợp lệ.') from None
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(reason='Nội dung cần là JSON object.')
        return data

    async def index(self, request):
        return web.FileResponse(STATIC / 'index.html')

    async def login(self, request):
        if not self.login_allowed:
            raise web.HTTPForbidden(reason='HTTP qua IP chỉ dùng xem giao diện. Dùng HTTPS hoặc localhost để đăng nhập quản trị.')
        data = await self.body(request)
        raw, session = await asyncio.to_thread(self.auth.exchange, data.get('code'), request.remote or 'unknown')
        try:
            await self.principal(session)
        except BaseException:
            await asyncio.to_thread(self.auth.revoke, raw)
            raise
        response = web.json_response({'ok': True})
        response.set_cookie(COOKIE, raw, max_age=8 * 3600, httponly=True,
                            secure=urlsplit(self.origin).scheme == 'https', samesite='Strict', path='/')
        log.info('dashboard.logged_in guild=%s user=%s', session.guild_id, session.user_id)
        return response

    async def logout(self, request):
        await asyncio.to_thread(self.auth.revoke, request.cookies.get(COOKIE))
        response = web.json_response({'ok': True})
        response.del_cookie(COOKIE, path='/')
        return response

    async def state(self, request):
        guild = request['guild']
        channels, roles = await asyncio.gather(fetch_guild_channels(guild), guild.fetch_roles())
        cfg, sections, welcome = await asyncio.gather(
            asyncio.to_thread(self.store.db.settings, guild.id),
            asyncio.to_thread(self.catalog.service.sections, guild.id),
            asyncio.to_thread(self.community.service.settings, guild.id))
        result = {'csrf': request['session'].csrf, 'guild': {'id': str(guild.id), 'name': guild.name},
            'user': {'name': request['member'].display_name}, 'settings': cfg, 'sections': sections,
            'community': {**welcome, 'auto_role_ids': [str(value) for value in welcome['auto_role_ids']]},
            'channels': [{'id': str(ch.id), 'name': ch.name} for ch in channels if isinstance(ch, discord.TextChannel)],
            'categories': [{'id': str(ch.id), 'name': ch.name} for ch in channels if isinstance(ch, discord.CategoryChannel)],
            'roles': [{'id': str(role.id), 'name': role.name} for role in roles if not role.is_default() and not role.managed]}
        return web.json_response(json_safe(result))

    async def products(self, request):
        try:
            page = int(request.query.get('page', '1'))
        except ValueError:
            raise StoreError('Trang không hợp lệ.') from None
        integer(page, 'Trang', 1, 10000)
        return web.json_response(json_safe(await asyncio.to_thread(self.catalog.service.products, request['guild'].id, page)))

    async def save_product(self, request):
        data = await self.body(request)
        guild, actor = request['guild'].id, request['member'].id
        sku = text(data.get('sku'), 'SKU', 32).upper()
        name = text(data.get('name'), 'Tên sản phẩm', 100)
        description = text(data.get('description', ''), 'Mô tả', 1000, required=False)
        price = integer(data.get('price'), 'Giá', 1000)
        if data.get('edit') is True:
            delta = integer(data.get('stock_delta', 0), 'Thay đổi kho', -1_000_000, 1_000_000)
            active = data.get('active', True)
            if type(active) is not bool:
                raise StoreError('Trạng thái bán không hợp lệ.')
            await asyncio.to_thread(self.store.db.edit_product, guild, actor, sku, price, delta, active, name, description)
        else:
            stock = integer(data.get('stock'), 'Tồn kho', 0, 1_000_000)
            await asyncio.to_thread(self.store.db.add_product, guild, actor, sku, name, description, price, stock)
        return web.json_response({'ok': True})

    async def save_section(self, request):
        data = await self.body(request)
        data['channel_id'] = snowflake(data.get('channel_id'))
        data.pop('category_id', None)
        guild = request['guild']
        channel = await guild.fetch_channel(data['channel_id'])
        if not isinstance(channel, discord.TextChannel):
            raise StoreError('Chọn kênh văn bản để đăng panel.')
        section = await asyncio.to_thread(self.catalog.service.save_section, guild.id, request['member'].id,
                                          data, request.match_info.get('section'))
        return web.json_response({'id': section})

    async def save_entry(self, request):
        data = await self.body(request)
        entry = await asyncio.to_thread(self.catalog.service.save_entry, request['guild'].id, request['member'].id,
            request.match_info['section'], data, request.match_info.get('entry'))
        return web.json_response({'id': entry})

    async def delete_entry(self, request):
        await asyncio.to_thread(self.catalog.service.delete_entry, request['guild'].id, request['member'].id,
                                request.match_info['section'], request.match_info['entry'])
        return web.json_response({'ok': True})

    async def delete_section(self, request):
        await asyncio.to_thread(self.catalog.service.delete_section, request['guild'].id, request['member'].id, request.match_info['section'])
        return web.json_response({'ok': True})

    async def publish(self, request):
        return web.json_response(await self.catalog.publish(request['guild'], request.match_info['section']))

    async def settings(self, request):
        from store import private_log
        data = await self.body(request)
        guild = request['guild']
        roles = await guild.fetch_roles()
        role = discord.utils.get(roles, id=snowflake(data.get('staff_role_id')))
        if not role or role.is_default() or role.managed:
            raise StoreError('Chọn role nhân viên riêng.')
        channel = await guild.fetch_channel(snowflake(data.get('log_channel_id')))
        if not isinstance(channel, discord.TextChannel) or not private_log(channel, role.id, self.bot.user.id):
            raise StoreError('Kênh log cần riêng tư: chỉ nhân viên, bot và admin được xem.')
        me = await guild.fetch_member(self.bot.user.id)
        perms = channel.permissions_for(me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            raise StoreError('Bot cần xem, gửi tin và nhúng liên kết tại kênh log.')
        await asyncio.to_thread(self.store.db.configure, guild.id, request['member'].id, role.id, channel.id)
        return web.json_response({'ok': True})

    async def ticket_panel(self, request):
        data = await self.body(request)
        kind = data.get('kind')
        if kind not in ('sales', 'warranty'):
            raise StoreError('Loại ticket không hợp lệ.')
        guild = request['guild']
        channel = await guild.fetch_channel(snowflake(data.get('channel_id')))
        category = await guild.fetch_channel(snowflake(data.get('category_id')))
        if not isinstance(channel, discord.TextChannel) or not isinstance(category, discord.CategoryChannel):
            raise StoreError('Chọn đúng kênh panel/category ticket.')
        await self.store.rooms.publish(SimpleNamespace(guild=guild, author=request['member']), kind, channel, category)
        return web.json_response({'ok': True})

    async def welcome(self, request):
        data = await self.body(request)
        guild, actor = request['guild'].id, request['member'].id
        if data.get('enabled') is False:
            await asyncio.to_thread(self.community.service.disable_welcome, guild, actor)
        else:
            message = validate_template(text(data.get('message'), 'Lời chào', 1500))
            channel_id = snowflake(data.get('channel_id'))
            await self.community.welcome_channel(request['guild'], channel_id)
            await asyncio.to_thread(self.community.service.set_welcome, guild, actor, channel_id, message)
        return web.json_response({'ok': True})

    async def autoroles(self, request):
        data = await self.body(request)
        values = data.get('role_ids')
        if not isinstance(values, list) or len(values) > 10:
            raise StoreError('Chọn tối đa 10 auto-role.')
        ids = list(dict.fromkeys(snowflake(value) for value in values))
        guild = request['guild']
        roles, me = await asyncio.gather(guild.fetch_roles(), guild.fetch_member(self.bot.user.id))
        for role_id in ids:
            role = discord.utils.get(roles, id=role_id)
            if not role:
                raise StoreError('Role đã bị xóa.')
            validate_autorole(guild, role, me, request['member'])
        await asyncio.to_thread(self.community.service.replace_roles, guild.id, request['member'].id, ids)
        return web.json_response({'ok': True})

    async def orders(self, request):
        raw = request.query.get('page', '1')
        if not raw.isascii() or not raw.isdigit() or len(raw) > 9 or int(raw) < 1:
            raise StoreError('Trang không hợp lệ.')
        result = await asyncio.to_thread(self.store.db.list_orders, request['guild'].id, page=int(raw),
                                         with_total='page' in request.query)
        return web.json_response(json_safe(result))

    async def order_action(self, request):
        code = snowflake(request.match_info['code'])
        guild, actor, action = request['guild'].id, request['member'].id, request.match_info['action']
        if action == 'paid':
            await asyncio.to_thread(self.store.db.manual_paid, code, guild, actor)
        elif action == 'cancel':
            await asyncio.to_thread(self.store.db.manual_cancel, code, guild, actor, staff=True)
        elif action in ('process', 'complete'):
            await asyncio.to_thread(self.store.db.advance, code, guild, actor, 'fulfilling' if action == 'process' else 'completed')
        else:
            raise StoreError('Hành động đơn hàng không hợp lệ.')
        return web.json_response({'ok': True})


async def setup(bot):
    store, community = bot.get_cog('Store'), bot.get_cog('Community')
    if not store or not community:
        raise RuntimeError('Load store and community before dashboard')
    service = CatalogService(store.db)
    await asyncio.to_thread(service.initialize)
    auth = DashboardAuth(db=store.db)
    await asyncio.to_thread(auth.initialize)
    await bot.add_cog(Dashboard(bot, store, community, service, auth=auth))
