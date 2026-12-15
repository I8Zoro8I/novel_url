"""Open an isolated browser for manual interaction; never solve a challenge in code."""
import time
from http.cookiejar import Cookie, CookieJar
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .challenge import HumanVerification, VerificationInterrupted, check_access
from .network import check_public, normal


def origin(url):
    target = urlsplit(url)
    return target.scheme, target.hostname, target.port or (443 if target.scheme == "https" else 80)


def site_cookies(cookies, host):
    jar = CookieJar()
    for item in cookies:
        domain = item["domain"].lower()
        if item.get("partitionKey") or not (host == domain.lstrip(".") or
                                            domain.startswith(".") and host.endswith(domain)):
            continue
        expires = int(item["expires"]) if item["expires"] >= 0 else None
        jar.set_cookie(Cookie(0, item["name"], item["value"], None, False, domain,
                              domain.startswith("."), domain.startswith("."), item["path"], True,
                              item["secure"], expires, expires is None, None, None, {}))
    return jar


def verify(network, url, opened, confirmed, check, *, timeout=300):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise VerificationInterrupted("人工验证需要 Playwright 和 Microsoft Edge，安装方法见部署文档。") from exc

    url = normal(url)
    expected = origin(url)
    check_public(url)
    try:
        network.allowed_delay(url)
    except HumanVerification:
        # Human browsing is allowed here; the downloader rechecks robots.txt with the verified session.
        pass
    check()
    try:
        with sync_playwright() as pw:
            args = [] if network.system_proxy else ["--no-proxy-server"]
            browser = pw.chromium.launch(channel="msedge", headless=False, chromium_sandbox=True, args=args)
            try:
                context = browser.new_context(service_workers="block", accept_downloads=False)
                tab = context.new_page()
                context.on("page", lambda popup: popup.close())
                context.route_web_socket("**/*", lambda ws: ws.close())

                def allow_public(route):
                    req = route.request
                    try:
                        address = normal(req.url)
                        if req.is_navigation_request() and req.frame == tab.main_frame:
                            if origin(address) != expected:
                                return route.abort()
                        check_public(address)
                    except (OSError, ValueError, Error):
                        return route.abort()
                    return route.continue_()

                context.route("**/*", allow_public)
                tab.goto(url, wait_until="commit", timeout=20_000)
                opened()
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    check()
                    if tab.is_closed():
                        raise VerificationInterrupted("验证窗口已关闭，任务仍在等待人工验证。")
                    if confirmed():
                        if origin(tab.url) != expected:
                            raise VerificationInterrupted("请在来源网站完成验证后再继续。")
                        try:
                            check_access(url, BeautifulSoup(tab.content(), "html.parser"))
                        except HumanVerification as exc:
                            raise VerificationInterrupted("网站仍显示验证内容，请完成验证后再继续。") from exc
                        cookies = site_cookies(context.cookies(), expected[1])
                        if not len(cookies):
                            raise VerificationInterrupted("没有取得来源站点的验证会话，请完成验证后重试。")
                        return cookies
                    tab.wait_for_timeout(200)
                raise VerificationInterrupted("人工验证已超时，任务仍在等待人工验证。")
            finally:
                browser.close()
    except Error as exc:
        raise VerificationInterrupted("验证窗口无法打开或已关闭，请检查 Microsoft Edge 和来源网站。") from exc
