"""Діагностика: які способи отримання сторінки ДТЕК проходять антибот з GitHub Actions."""
URL = "https://www.dtek-krem.com.ua/ua/shutdowns"
OK = "DisconSchedule.fact"

def report(name, status, html):
    print(f"[{name}] статус={status} розмір={len(html)} дані_графіка={OK in html} incapsula={'Incapsula' in html}", flush=True)

try:
    from curl_cffi import requests as cr
    for imp in ("chrome124", "chrome131", "safari17_0"):
        try:
            r = cr.get(URL, impersonate=imp, timeout=40, headers={"Accept-Language": "uk-UA,uk;q=0.9"})
            report(f"curl_cffi/{imp}", r.status_code, r.text)
        except Exception as e:
            print(f"[curl_cffi/{imp}] помилка {e}", flush=True)
except Exception as e:
    print("curl_cffi недоступний:", e)

from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    for headless in (False, True):
        try:
            b = p.chromium.launch(channel="chrome", headless=headless,
                                  args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
            ctx = b.new_context(locale="uk-UA", timezone_id="Europe/Kyiv", viewport={"width": 1400, "height": 900})
            ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
            pg = ctx.new_page()
            resp = pg.goto(URL, wait_until="domcontentloaded", timeout=40000)
            for _ in range(6):
                pg.wait_for_timeout(5000)
                if OK in pg.content():
                    break
            report(f"chrome headless={headless}", resp.status if resp else None, pg.content())
            b.close()
        except Exception as e:
            print(f"[chrome headless={headless}] помилка {type(e).__name__}: {e}", flush=True)
