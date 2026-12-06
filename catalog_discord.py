"""Discord rendering and persistent product choices for per-channel catalogs."""
import asyncio
import logging

import discord

from diagnostics import interaction_context
from store_db import StoreError

log = logging.getLogger(__name__)


def price_label(entry, product=None):
    from store import money
    if entry['kind'] == 'product':
        return money(product['price']) if product and product['active'] else 'Tạm ngừng bán'
    low, high = entry['price_min'], entry['price_max']
    if low is not None:
        return (f"{money(low)} – {money(high)}" if high is not None and high != low else f"Từ {money(low)}") + ' · giá tham khảo'
    return 'Trao đổi để báo giá'


class CatalogOrderButton(discord.ui.DynamicItem[discord.ui.Button],
                         template=r'manageandstore:catalog:order:(?P<section>[0-9a-f]{16}):(?P<entry>[0-9a-f]{16}):(?P<sku>[A-Za-z0-9_-]{1,32})'):
    def __init__(self, section_id, entry_id, sku):
        self.section_id, self.entry_id, self.sku = section_id, entry_id, sku
        super().__init__(discord.ui.Button(label='Đặt sản phẩm này', style=discord.ButtonStyle.green,
                         custom_id=f'manageandstore:catalog:order:{section_id}:{entry_id}:{sku}'))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match['section'], match['entry'], match['sku'])

    async def callback(self, interaction):
        await interaction.response.send_modal(CatalogBuyModal(self.section_id, self.entry_id, self.sku))


class CatalogBuyModal(discord.ui.Modal, title='Đặt sản phẩm trong ticket'):
    quantity: discord.ui.TextInput['CatalogBuyModal'] = discord.ui.TextInput(label='Số lượng', default='1', min_length=1, max_length=3)

    def __init__(self, section_id, entry_id, sku):
        super().__init__(timeout=300)
        self.section_id, self.entry_id, self.sku = section_id, entry_id, sku
        self.title = f'Đặt {sku}'[:45]

    async def on_submit(self, interaction):
        interaction_context(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            dashboard = interaction.client.get_cog('Dashboard')
            if not dashboard or not interaction.guild:
                raise StoreError('Tính năng chưa sẵn sàng. Thử lại sau.')
            section, entry = await dashboard.catalog.entry(interaction.guild_id, self.section_id, self.entry_id)
            if entry['kind'] != 'product':
                raise StoreError('Mục này cần trao đổi với nhân viên để báo giá.')
            if entry['sku'] != self.sku:
                raise StoreError('Mục đã đổi sang sản phẩm khác. Chọn lại tại panel mới nhất trước khi đặt.')
            try:
                quantity = int(self.quantity.value)
            except ValueError:
                raise StoreError('Số lượng phải là số nguyên.') from None
            cog = dashboard.catalog.cog
            ticket = await asyncio.to_thread(cog.db.ticket, interaction.guild_id, channel=interaction.channel_id)
            if not ticket:
                raise StoreError('Đặt hàng trong ticket mua hàng của bạn.')
            order, warning = await cog.place_order(interaction.guild_id, interaction.user.id, entry['sku'], quantity,
                                                    channel=interaction.channel_id)
            warning += await cog.ticket_delivery(interaction.guild, order)
            from store import payment_message
            await interaction.followup.send(warning, **payment_message(order), ephemeral=True)
            log.info('catalog.order_created order=%s section=%s entry=%s', order['code'], self.section_id, self.entry_id)
        except StoreError as exc:
            log.warning('catalog.purchase_rejected reason=%s', exc)
            await interaction.followup.send(str(exc), ephemeral=True)
        except Exception:
            log.exception('catalog.purchase_failed')
            await interaction.followup.send(f'Có lỗi xử lý. Mã tra log: {interaction.id}. Kiểm tra /store orders trước khi đặt lại.', ephemeral=True)


class CatalogView(discord.ui.View):
    """Route clicks on old price lists to the dedicated sales panel."""
    def __init__(self, manager):
        super().__init__(timeout=None)
        self.manager = manager
        select = discord.ui.Select(custom_id='manageandstore:catalog:choose:v1',
                                   options=[discord.SelectOption(label='Bảng giá cũ', value='none')])
        select.callback = self.choose
        self.add_item(select)

    async def choose(self, interaction):
        from store import sales_channel, sales_hint
        await interaction.response.defer(ephemeral=True, thinking=True)
        channel_id = await sales_channel(self.manager.cog.db, interaction.guild_id)
        await interaction.followup.send(sales_hint(channel_id), ephemeral=True)


class CatalogManager:
    def __init__(self, cog, service):
        self.cog, self.service = cog, service
        self.lock = asyncio.Lock()
        self.view = CatalogView(self)

    async def entry(self, guild, section_id, entry_id):
        section = await asyncio.to_thread(self.service.section, guild, section_id)
        entry = next((entry for entry in section['entries'] if entry['id'] == entry_id), None)
        if not entry:
            raise StoreError('Mục đã bị thay đổi/xóa. Chọn lại tại panel mới nhất.')
        return section, entry

    def render(self, section):
        from store import safe, sales_hint
        embed = discord.Embed(title=section['name'], description=section['description'] or None,
                              color=discord.Color.from_rgb(99, 102, 241))
        for entry in section['entries']:
            product = {key: entry.get('live_' + key) for key in ('active', 'price', 'stock')}
            value = price_label(entry, product)
            if entry['kind'] == 'product' and product['active']:
                stock = f"Còn {product['stock']}" if product['stock'] else "Hết hàng"
                value += f" · {stock} · SKU `{entry['sku']}`"
            if entry['description']:
                value += '\n' + safe(entry['description'])[:145]
            embed.add_field(name=safe(entry['title'])[:100], value=value[:220], inline=False)
        embed.add_field(name="Mua hàng", value=sales_hint(section.get('sales_channel_id')), inline=False)
        return embed

    async def sync_panels(self, bot):
        from store import storefront_embed
        async with self.lock:
            updates = await asyncio.to_thread(self.service.pending_panels)
            for panel, snapshot in updates:
                message_id = panel['message_id']
                if not bot.get_guild(panel['guild_id']):
                    continue
                try:
                    channel = bot.get_partial_messageable(panel['channel_id'], guild_id=panel['guild_id'])
                    message = channel.get_partial_message(message_id)
                    if panel['section_id']:
                        embed = self.render(snapshot)
                    else:
                        embed = storefront_embed(snapshot['page'], snapshot['rows'], snapshot['sales_channel_id'])
                    await message.edit(embed=embed, view=None, allowed_mentions=discord.AllowedMentions.none())
                except discord.NotFound:
                    snapshot = None
                    log.warning('panel.removed message=%s', message_id)
                except Exception:
                    log.exception('panel.sync_failed guild=%s channel=%s message=%s',
                                  panel['guild_id'], panel['channel_id'], message_id)
                    continue
                await asyncio.to_thread(self.service.panel_synced, message_id, snapshot)

    async def publish(self, guild, section_id):
        async with self.lock:
            section = await asyncio.to_thread(self.service.section, guild.id, section_id)
            if not section['entries']:
                raise StoreError('Thêm ít nhất một mục trước khi đăng panel.')
            channel = await guild.fetch_channel(section['channel_id'])
            if not isinstance(channel, discord.TextChannel):
                raise StoreError('Chọn kênh văn bản để đăng panel.')
            from store import sales_channel
            section['sales_channel_id'] = await sales_channel(self.cog.db, guild.id)
            me = guild.me or await guild.fetch_member(self.cog.bot.user.id)
            perms = channel.permissions_for(me)
            if not all((perms.view_channel, perms.send_messages, perms.embed_links, perms.read_message_history)):
                raise StoreError('Bot cần View Channel, Send Messages, Embed Links, Read Message History tại kênh panel.')
            embed = self.render(section)
            message = None
            if section['message_id']:
                try:
                    message = await channel.fetch_message(section['message_id'])
                except discord.NotFound:
                    pass
            if message:
                await message.edit(embed=embed, view=None, allowed_mentions=discord.AllowedMentions.none())
            else:
                message = await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            await asyncio.to_thread(self.service.published, guild.id, section_id, channel.id, message.id, section['revision'], section)
            log.info('catalog.published section=%s channel=%s message=%s revision=%s', section_id, channel.id, message.id, section['revision'])
            return {'channel_id': str(channel.id), 'message_id': str(message.id),
                    'url': f'https://discord.com/channels/{guild.id}/{channel.id}/{message.id}'}
