"""A visible, job-local Edge session. All Playwright objects stay on their owner thread."""
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

import httpx
from bs4 import BeautifulSoup

from .challenge import HumanVerification, VerificationInterrupted, check_access
from .network import check_public, normal


def proxy_for(url):
    target = urlsplit(url)
    if proxy_bypass(target.hostname):
        return None
    settings = getproxies()
    server = settings.get(target.scheme) or settings.get("all")
    if not server:
        return None
    parsed = urlsplit(server)
    if parsed.username or parsed.password:
        raise VerificationInterrupted("验证窗口不支持含账号密码的代理地址。")
    return {"server": server}


class BrowserSession:
    def __init__(self, url):
        self.origin = urlsplit(url)[:2]
        self.owner = ThreadPoolExecutor(1)
        self.pw = self.browser = self.tab = None
        self.confirmed_page = None

    def matches(self, url):
        return urlsplit(url)[:2] == self.origin

    def close(self):
        try:
            self.owner.submit(self._close).result()
        finally:
            self.owner.shutdown()

    def _close(self):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.pw:
                self.pw.stop()

    def interact(self, *args):
        return self.owner.submit(self._interact, *args).result()

    def _interact(self, network, url, opened, confirmed, check, timeout, rejected):
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError as exc:
            raise VerificationInterrupted("请安装 Playwright 和 Microsoft Edge 后重试。") from exc
        try:
            if not self.tab:
                self.pw = sync_playwright().start()
                args = [] if network.system_proxy else ["--no-proxy-server"]
                self.browser = self.pw.chromium.launch(channel="msedge", headless=False,
                                                       chromium_sandbox=True, args=args,
                                                       proxy=proxy_for(url) if network.system_proxy else None)
                self.context = self.browser.new_context(service_workers="block", accept_downloads=False)
                self.tab = self.context.new_page()
                self.context.on("page", lambda popup: popup.close())
                self.context.route_web_socket("**/*", lambda ws: ws.close())

                def allow_public(route):
                    req = route.request
                    try:
                        address = normal(req.url)
                        if req.is_navigation_request() and req.frame == self.tab.main_frame:
                            if not self.matches(address):
                                return route.abort()
                        check_public(address)
                    except (OSError, ValueError, Error):
                        return route.abort()
                    return route.continue_()

                self.context.route("**/*", allow_public)
            tab = self.tab
            try:
                tab.goto(url, wait_until="commit", timeout=30_000)
            except Error as exc:
                if "ERR_ABORTED" not in str(exc) or tab.is_closed():
                    raise
                # Some verification forms replace the initial navigation immediately.
                tab.wait_for_url(lambda current: self.matches(current), wait_until="commit", timeout=8000)
            tab.bring_to_front()
            opened()
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                check()
                if tab.is_closed():
                    raise VerificationInterrupted("窗口已关闭，可重新打开验证。")
                if confirmed():
                    if not self.matches(tab.url):
                        raise VerificationInterrupted("请在来源网站完成验证。")
                    try:
                        tab.wait_for_load_state("domcontentloaded", timeout=10_000)
                        html = tab.content()
                        check_access(url, BeautifulSoup(html, "html.parser"))
                    except (HumanVerification, Error):
                        rejected()
                        continue
                    if tab.url == url:
                        self.confirmed_page = (url, html)
                    return
                tab.wait_for_timeout(200)
            raise VerificationInterrupted("人工验证已超时，任务仍在等待。")
        except Error as exc:
            reason = str(exc).partition("net::")[2].partition(" ")[0]
            detail = reason if reason.startswith("ERR_") else "页面关闭或加载超时"
            raise VerificationInterrupted(f"验证窗口未就绪（{detail}），请检查 Edge 和来源网站。") from exc

    def request(self, url):
        return self.owner.submit(self._request, url).result()

    def _request(self, url):
        from playwright.sync_api import Error
        if not self.matches(url):
            raise ValueError("验证会话仅供原站点使用")
        try:
            if self.tab.is_closed():
                raise HumanVerification(url)
            # Share the browser's own cookie store without exporting login data.
            response = self.context.request.get(url, max_redirects=0, timeout=20_000)
            try:
                data = response.body()
                if len(data) > 8_000_000:
                    raise ValueError("页面过大")
                return httpx.Response(response.status, headers=response.headers,
                                      request=httpx.Request("GET", url)), data
            finally:
                response.dispose()
        except Error as exc:
            if self.tab.is_closed() or not self.browser.is_connected():
                raise HumanVerification(url) from exc
            raise httpx.TransportError("浏览器请求中断") from exc

    def page(self, url, network):
        if self.confirmed_page and self.confirmed_page[0] == url:
            _, html = self.confirmed_page
            self.confirmed_page = None
            return url, BeautifulSoup(html, "html.parser")
        return network.html_page(url)


def verify(network, url, opened, confirmed, check, *, timeout=300, rejected=lambda: None):
    url = normal(url)
    check_public(url)
    try:
        network.allowed_delay(url)
    except HumanVerification:
        pass
    check()
    if network.browser and not network.browser.matches(url):
        network.browser.close()
        network.browser = None
    if not network.browser:
        network.browser = BrowserSession(url)
    network.browser.interact(network, url, opened, confirmed, check, timeout, rejected)
    network.rules.clear()
