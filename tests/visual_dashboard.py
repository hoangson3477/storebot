"""Optional local browser smoke test; uses disposable fixtures, never the user's .env/DB."""
import asyncio
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp


async def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from test_dashboard_http import DashboardHTTPTests

    output = Path(__file__).resolve().parents[1] / 'data' / 'web-qa'
    output.mkdir(parents=True, exist_ok=True)
    fixture = DashboardHTTPTests('test_anonymous_cannot_read_configuration')
    await fixture.asyncSetUp()
    profile = tempfile.TemporaryDirectory(prefix='storebot-browser-', ignore_cleanup_errors=True)
    browser = None
    try:
        service = fixture.dashboard.catalog.service
        section = service.save_section(1, 9, {'name':'Acc Liên Quân', 'description':'Chọn loại tài khoản bạn cần. Đội ngũ shop sẽ hỗ trợ trong ticket riêng.',
                                             'channel_id':5001, 'category_id':6001})
        service.save_entry(1, 9, section, {'title':'Acc reg (tùy độ hiếm)', 'kind':'inquiry', 'price_min':35000,
                                        'price_max':90000, 'description':'Trao đổi về rank, skin và độ hiếm trước khi chốt giá.'})
        service.save_entry(1, 9, section, {'title':'Acc nhu cầu riêng', 'kind':'inquiry',
                                        'description':'Gửi yêu cầu và ngân sách của bạn trong ticket.'})
        fixture.db.configure(1, 9, 111, 112)
        fixture.channel.send = AsyncMock(return_value=SimpleNamespace(id=9001))
        fixture.channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True,
                                                                       embed_links=True, read_message_history=True)
        code = fixture.dashboard.auth.issue(1, 9)
        edge = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')
        browser = subprocess.Popen([str(edge), '--headless=new', '--disable-gpu', '--no-first-run', '--no-sandbox',
            '--no-default-browser-check', '--remote-debugging-port=0', '--user-data-dir=' + profile.name, 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        port_file = Path(profile.name) / 'DevToolsActivePort'
        for _ in range(100):
            if port_file.exists():
                break
            await asyncio.sleep(.1)
        port = int(port_file.read_text().splitlines()[0])
        errors = []
        async with aiohttp.ClientSession() as session:
            target = await (await session.put(f'http://127.0.0.1:{port}/json/new?about:blank')).json()
            async with session.ws_connect(target['webSocketDebuggerUrl']) as ws:
                number = 0
                async def command(method, params=None):
                    nonlocal number
                    number += 1
                    identity = number
                    await ws.send_json({'id':identity, 'method':method, 'params':params or {}})
                    while True:
                        raw = await ws.receive(timeout=20)
                        if raw.type != aiohttp.WSMsgType.TEXT:
                            raise RuntimeError(f'Browser connection closed: type={raw.type} data={raw.data}')
                        data = json.loads(raw.data)
                        if data.get('method') == 'Runtime.exceptionThrown':
                            errors.append(str(data['params'].get('exceptionDetails')))
                        if data.get('id') == identity:
                            if 'error' in data:
                                raise RuntimeError(data['error'])
                            return data.get('result', {})
                async def evaluate(script):
                    result = await command('Runtime.evaluate', {'expression':script, 'awaitPromise':True, 'returnByValue':True})
                    if 'exceptionDetails' in result:
                        raise RuntimeError(result['exceptionDetails'])
                    return result.get('result', {}).get('value')
                await command('Runtime.enable')
                await command('Page.enable')
                await command('Emulation.setDeviceMetricsOverride', {'width':1440, 'height':1050, 'deviceScaleFactor':1, 'mobile':False})
                await command('Page.navigate', {'url':fixture.dashboard.origin})
                await evaluate("(async()=>{for(let i=0;i<100&&!document.getElementById('login-code');i++)await new Promise(r=>setTimeout(r,50));return true})()")
                result = await command('Page.captureScreenshot', {'format':'png'})
                (output / 'login.png').write_bytes(base64.b64decode(result['data']))
                await evaluate("document.getElementById('login-code').value=" + json.dumps(code) + ";document.getElementById('login-form').requestSubmit();")
                ready = await evaluate("(async()=>{for(let i=0;i<150;i++){if(!document.getElementById('workspace').hidden&&document.querySelector('.entry-row'))return true;await new Promise(r=>setTimeout(r,50))}return document.getElementById('login-error').textContent})()")
                if ready is not True:
                    raise AssertionError('Login failed: ' + str(ready))
                result = await command('Page.captureScreenshot', {'format':'png'})
                (output / 'desktop.png').write_bytes(base64.b64decode(result['data']))
                await evaluate("document.getElementById('publish-section').click()")
                published = await evaluate("(async()=>{for(let i=0;i<150;i++){if(!document.getElementById('published-link').hidden)return true;await new Promise(r=>setTimeout(r,50))}return document.getElementById('global-error').textContent})()")
                if published is not True:
                    raise AssertionError('Publish failed: ' + str(published))
                await command('Emulation.setDeviceMetricsOverride', {'width':390, 'height':844, 'deviceScaleFactor':1, 'mobile':True})
                await evaluate('window.scrollTo(0,0)')
                await asyncio.sleep(.2)
                result = await command('Page.captureScreenshot', {'format':'png'})
                (output / 'mobile.png').write_bytes(base64.b64decode(result['data']))
                overflow = await evaluate('document.documentElement.scrollWidth>window.innerWidth')
                if overflow:
                    raise AssertionError('Mobile page overflows horizontally')
                await evaluate("document.querySelector('[data-page=products]').click();document.getElementById('new-product').click();"
                    "document.getElementById('product-sku').value='QA-KEY';document.getElementById('product-name').value='Sản phẩm thử';"
                    "document.getElementById('product-price').value='45000';document.getElementById('product-stock').value='3';"
                    "document.getElementById('product-form').requestSubmit();")
                saved = await evaluate("(async()=>{for(let i=0;i<100;i++){if(!document.getElementById('product-dialog').open&&document.getElementById('product-table').textContent.includes('QA-KEY'))return true;await new Promise(r=>setTimeout(r,50))}return document.getElementById('product-error').textContent})()")
                if saved is not True:
                    raise AssertionError('Product editor failed: ' + str(saved))
                await evaluate("(async()=>{await api('/sections/" + section + "/entries',{method:'POST',data:{title:'<img src=x onerror=window.__xss=1>',kind:'inquiry'}});await reload();})()")
                xss = await evaluate('Boolean(window.__xss)||document.querySelectorAll("#entry-list img,#preview-entries img").length>0')
                if xss:
                    raise AssertionError('Unescaped catalog HTML')
                fixture.db.add_product(1, 9, 'PAGE', 'Test', '', 10000, 11)
                for buyer in range(11):
                    fixture.db.reserve(1, buyer + 10, 'PAGE', 1, 'manual', ttl=-1)
                fixture.db.maintenance()
                await evaluate("document.querySelector('[data-page=orders]').click()")
                for page, count, button in [(1, 10, "next"), (2, 1, "prev"), (1, 10, None)]:
                    ready = await evaluate(f"""(async()=>{{
                        for(let i=0;i<100;i++){{
                            if(document.querySelectorAll('#order-table [data-action=cancel]').length === {count}
                                && document.getElementById('order-page').textContent.includes('Trang {page} / 2')) return true;
                            await new Promise(r=>setTimeout(r,50));
                        }}
                        return false;
                    }})()""")
                    if not ready:
                        raise AssertionError('Order pagination or review actions failed')
                    if button:
                        await evaluate(f"document.getElementById('order-{button}').click()")
                if errors:
                    raise AssertionError(errors)
                print(json.dumps({'screenshots':str(output), 'login':True, 'publish':True,
                                  'product_editor':saved, 'xss':xss, 'mobile_overflow':overflow, 'browser_errors':errors}))
    finally:
        if browser and browser.poll() is None:
            browser.terminate()
            try:
                browser.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser.kill()
        profile.cleanup()
        await fixture.asyncTearDown()


if __name__ == '__main__':
    asyncio.run(main())
