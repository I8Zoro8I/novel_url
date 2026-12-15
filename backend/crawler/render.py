"""Render a dynamic shell through the same network checks as static pages."""
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from .challenge import HumanVerification


def render(net, url, soup, selector=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("此站点需要安装可选 Playwright 组件") from exc
    origin = urlsplit(url)[:2]
    challenges = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        try:
            ctx = browser.new_context(service_workers="block", accept_downloads=False)
            ctx.route_web_socket("**/*", lambda sock: sock.close())

            def serve(route):
                req = route.request
                if req.resource_type == "document" and req.url == url:
                    return route.fulfill(content_type="text/html; charset=utf-8", body=str(soup))
                if (req.method != "GET" or urlsplit(req.url)[:2] != origin or
                        req.resource_type not in ("script", "xhr", "fetch")):
                    return route.abort()
                try:
                    final, data, _ = net.fetch(req.url, same_origin=url)
                except HumanVerification:
                    challenges.append(url)
                    return route.abort()
                except Exception:
                    return route.abort()
                mime = "application/javascript" if req.resource_type == "script" else "application/json"
                return route.fulfill(body=data, content_type=mime)

            ctx.route("**/*", serve)
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if selector:
                page.wait_for_selector(selector, state="attached", timeout=15000)
            else:
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
            if challenges:
                raise HumanVerification(url)
            return BeautifulSoup(page.content(), "html.parser")
        finally:
            browser.close()
