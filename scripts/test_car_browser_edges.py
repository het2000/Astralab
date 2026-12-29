"""Local browser regression suite against a user-supplied QA web extraction.
No APK/third-party source bundled. All external requests intercepted; no live API.
Usage: PYTHONPATH=<playwright-library> python3 scripts/test_car_browser_edges.py WEB_ROOT
"""
import asyncio
import functools
import http.server
import json
from pathlib import Path
import sys
import threading
from playwright.async_api import async_playwright, expect

SETTINGS = 'car-battle.settings.v1'
HISTORY = 'car-battle.history.v1'
FIXTURE = dict(opponent_car_name='Audi RS5 synthetic', opponent_0_100=4.0,
               opponent_0_100_two_pedals=3.9, launch_note='Mock only',
               confidence='high', variants=[], reason='Synthetic fixture')

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

async def run(root):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=['--no-sandbox'])
            try:
                for scenario in range(1, 7):
                    context = await browser.new_context(viewport={'width': 360, 'height': 740}, service_workers='block')
                    page = await context.new_page()
                    calls, unexpected, errors = [], [], []
                    mode = {'status': 200, 'data': FIXTURE}
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    async def intercept(route):
                        if route.request.url.startswith(f'http://127.0.0.1:{server.server_port}/'):
                            await route.continue_()
                        elif route.request.url == 'https://api.groq.com/openai/v1/chat/completions':
                            calls.append(route.request.post_data_json)
                            body = mode.get('raw', json.dumps({'choices': [{'message': {'content': json.dumps(mode['data'])}}]}))
                            await route.fulfill(status=mode['status'], content_type='application/json', body=body)
                        else:
                            unexpected.append(route.request.url)
                            await route.abort()
                    await context.route('**/*', intercept)
                    await page.goto(f'http://127.0.0.1:{server.server_port}/')
                    async def click(name):
                        await page.get_by_role('button', name=name, exact=True).click()
                    async def garage():
                        await click('Гараж')
                    async def save():
                        await click('ЗБЕРЕГТИ ГАРАЖ')
                    async def settings():
                        return await page.evaluate('(k)=>JSON.parse(localStorage.getItem(k))', SETTINGS)
                    async def configured(time='3.9'):
                        await garage()
                        await page.locator('input').nth(0).fill('BMW M3 synthetic')
                        await page.locator('input').nth(1).fill(time)
                        await page.locator('label').filter(has_text='Провайдер ШІ').locator('select').select_option('groq')
                        await page.locator('input[type=password]').first.fill('FAKE_TEST_ONLY')
                        await page.locator('label').filter(has_text='Модель groq').locator('select').select_option('openai/gpt-oss-120b')
                        await save()
                    async def battle(name='Audi RS5 synthetic', time=''):
                        await click('Бій')
                        await click('Вручну')
                        await page.locator('input').nth(0).fill(name)
                        await page.locator('input').nth(1).fill(time)
                    async def compare():
                        await click('ПЕРЕВІРИТИ 0–100')
                    async def error(text=None):
                        banner = page.locator('.error-banner')
                        await expect(banner).to_be_visible()
                        if text:
                            await expect(banner).to_contain_text(text)
                        assert not await page.locator('.result-card').count()
                    if scenario == 1:
                        await garage()
                        await page.locator('input').nth(0).fill('')
                        await save()
                        assert not await page.locator('input').first.evaluate('(e)=>e.checkValidity()')
                        await page.locator('input').nth(0).fill('   ')
                        await save()
                        await error('марку, модель')
                        await configured()
                        await battle('', '4')
                        await compare()
                        assert not await page.locator('input').first.evaluate('(e)=>e.checkValidity()')
                        await page.locator('input').nth(0).fill('   ')
                        await compare()
                        await error('Вкажіть авто опонента')
                        assert not calls
                    elif scenario == 2:
                        await configured()
                        for value in ['abc', '0', '-1', '1.49', '60.01', 'NaN', '3,9,1']:
                            await page.locator('input').nth(1).fill(value)
                            await save()
                            await error('від 1,5 до 60')
                            assert (await settings())['myTime'] == 3.9
                        for value, expected in [('1,5', 1.5), ('60', 60), ('3,9', 3.9), ('3.9', 3.9), ('', None)]:
                            await page.locator('input').nth(1).fill(value)
                            await save()
                            assert (await settings())['myTime'] == expected
                        await page.locator('input').nth(1).fill('3.9')
                        await save()
                        await battle(time='abc')
                        await compare()
                        await error('Час опонента')
                        await page.locator('input').nth(1).fill('60.01')
                        await compare()
                        await error('Час опонента')
                        for value in ['4,0', '4.0']:
                            await page.locator('input').nth(1).fill(value)
                            await compare()
                            await expect(page.locator('.result-card')).to_contain_text('Audi')
                        assert not calls
                    elif scenario == 3:
                        await configured()
                        await page.locator('label').filter(has_text='Провайдер ШІ').locator('select').select_option('gemini')
                        toggle = page.get_by_role('switch')
                        await toggle.check()
                        await toggle.uncheck()
                        await save()
                        assert (await settings())['useGoogleSearch'] is False
                        await page.locator('label').filter(has_text='Провайдер ШІ').locator('select').select_option('groq')
                        await save()
                        await battle()
                        await compare()
                        await expect(page.locator('.result-card')).to_contain_text('Audi')
                        history = await page.evaluate('(k)=>JSON.parse(localStorage.getItem(k))', HISTORY)
                        assert history[-1]['opponent']['withoutSearch'] is True
                        assert len(calls) == 1
                        assert calls[0]['response_format']['type'] == 'json_schema'
                    elif scenario == 4:
                        await configured()
                        await battle()
                        bounded_retry = await page.evaluate("typeof window.carBattleRetryRequest === 'function'")
                        for status in [400, 401, 429, 500, 503]:
                            before = len(calls)
                            mode.update(status=status)
                            await compare()
                            await error(f'HTTP {status}')
                            expected = 3 if bounded_retry and status in [429, 500, 503] else 1
                            assert len(calls) - before == expected
                        assert len(calls) == (11 if bounded_retry else 5)
                        assert (await settings())['myTime'] == 3.9
                    elif scenario == 5:
                        await configured()
                        await battle()
                        for raw in ['not-json', json.dumps({'choices': [{'message': {'content': 'not-json'}}]}), json.dumps({'choices': [{'message': {'content': json.dumps({'opponent_car_name': 42, 'opponent_0_100': 'fast', 'variants': []})}}]})]:
                            mode['raw'] = raw
                            await compare()
                            await error()
                        assert len(calls) == 3
                        assert (await settings())['myTime'] == 3.9
                    elif scenario == 6:
                        await configured('3,9')
                        await click('Визначити мій 0–100 через ШІ')
                        await expect(page.get_by_text('Замінити ваш ручний час заводською оцінкою ШІ?', exact=True)).to_be_visible()
                        await click('Залишити мій')
                        assert not calls
                        await battle()
                        await compare()
                        await expect(page.locator('.result-card')).to_contain_text('3.9')
                        assert len(calls) == 1
                        await page.reload()
                        await garage()
                        await expect(page.locator('input').nth(1)).to_have_value('3.9')
                        saved = await settings()
                        assert saved['myTime'] == 3.9 and saved['timeSource'] == 'manual'
                    assert all(call['model'] == 'openai/gpt-oss-120b' for call in calls)
                    assert not unexpected, f'Unexpected external request (blocked): {unexpected}'
                    assert not errors, f'Uncaught page errors: {errors}'
                    print(f'PASS scenario {scenario}; mocked Groq requests={len(calls)}; live requests=0', flush=True)
                    await context.close()
            finally:
                await browser.close()
    finally:
        server.shutdown()
        server.server_close()

if __name__ == '__main__':
    asyncio.run(run(Path(sys.argv[1]).resolve()))
