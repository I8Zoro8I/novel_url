import ipaddress
import re
import socket
import time
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from .challenge import HumanVerification, check_access

AGENT = "NovelURL/1.0 (+https://github.com/I8Zoro8I/novel_url)"


def normal(url, base=""):
    u = urlsplit(urljoin(base, url.strip()))
    if (u.scheme not in ("https", "http") or not u.hostname or u.username is not None
            or "\\" in u.netloc or u.port not in (None, 80, 443)):
        raise ValueError("请输入公开的 HTTP(S) 目录或章节网址")
    q = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_")])
    try:
        return str(httpx.URL(urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", q, ""))))
    except httpx.InvalidURL as exc:
        raise ValueError("请输入公开的 HTTP(S) 目录或章节网址") from exc


def check_public(url):
    for addr in socket.getaddrinfo(urlsplit(url).hostname, None):
        ip = ipaddress.ip_address(addr[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError("不允许访问本地或保留地址")


class NetworkError(ValueError):
    pass


class Network:
    def __init__(self, *, system_proxy=False):
        self.system_proxy = system_proxy
        self.client = self.make_client()
        self.browser = None
        self.rules = {}
        self.last = 0

    def make_client(self):
        return httpx.Client(timeout=20, headers={"User-Agent": AGENT},
                            trust_env=self.system_proxy)

    def close(self):
        if self.browser:
            self.browser.close()
            self.browser = None
        self.client.close()

    def request(self, url, delay):
        target = httpx.URL(url)
        for attempt in range(3):
            check_public(url)
            time.sleep(max(0, self.last + delay - time.monotonic()))
            self.last = time.monotonic()
            try:
                if self.browser and self.browser.matches(url):
                    res, raw = self.browser.request(url)
                else:
                    with self.client.stream("GET", target) as res:
                        buf = bytearray()
                        for chunk in res.iter_bytes(65536):
                            buf.extend(chunk)
                            if len(buf) > 8_000_000:
                                raise ValueError("页面过大")
                        raw = bytes(buf)
                if (attempt == 2 or not res.is_server_error
                        or res.headers.get("cf-mitigated", "").lower() == "challenge"):
                    return res, raw
            except httpx.TransportError:
                if attempt == 2:
                    raise
            time.sleep(2 ** attempt)

    def get(self, url, delay, purpose):
        target = urlsplit(url)
        context = f"{purpose}失败（{target.hostname}）"
        try:
            return self.request(url, delay)
        except socket.gaierror as exc:
            raise NetworkError(f"{context}：域名解析失败，请检查网址或 DNS。") from exc
        except httpx.TimeoutException as exc:
            raise NetworkError(f"{context}：请求超时，请稍后重试。") from exc
        except httpx.ConnectError as exc:
            scheme = target.scheme.upper()
            detail = "连接被重置" if "10054" in str(exc) else "无法建立连接"
            raise NetworkError(
                f"{context}：{scheme} {detail}。请在同一台电脑打开原链接确认站点可访问。"
            ) from exc
        except httpx.TransportError as exc:
            raise NetworkError(f"{context}：网络传输中断，请稍后重试。") from exc

    def robots(self, url):
        for _ in range(6):
            url = normal(url)
            res, raw = self.get(url, 1, "读取 robots.txt")
            if res.is_redirect and "location" in res.headers:
                url = urljoin(url, res.headers["location"])
                continue
            if res.headers.get("cf-mitigated", "").lower() == "challenge":
                raise HumanVerification(url)
            if res.status_code not in (404, 410) and re.search(rb"<(?:html|form|title)\b", raw[:4096], re.I):
                check_access(url, BeautifulSoup(raw, "html.parser"))
                raise ValueError("无法确认 robots.txt 规则，网站返回了网页")
            if res.status_code not in (404, 410):
                res.raise_for_status()
            rule = RobotFileParser()
            rule.parse(raw.decode("utf8", "ignore").splitlines() if res.is_success else [])
            return rule
        raise ValueError("robots.txt 重定向次数过多")

    def allowed_delay(self, url):
        base = urljoin(url, "/robots.txt")
        if base not in self.rules:
            try:
                self.rules[base] = self.robots(base)
            except HumanVerification as exc:
                if httpx.URL(exc.url).netloc != httpx.URL(url).netloc or urlsplit(exc.url).scheme != urlsplit(url).scheme:
                    raise ValueError("来源站点的 robots.txt 无法读取，已停止。") from exc
                raise HumanVerification(url) from exc
        rule = self.rules[base]
        if not rule.can_fetch(AGENT, url):
            raise ValueError("网站 robots.txt 禁止访问")
        return max(1, rule.crawl_delay(AGENT) or 0)

    def fetch(self, url, *, html=False, same_origin=None):
        for _ in range(6):
            url = normal(url)
            if same_origin and urlsplit(url)[:2] != urlsplit(same_origin)[:2]:
                raise ValueError("拒绝跨来源加载")
            res, raw = self.get(url, self.allowed_delay(url), "打开页面")
            challenge = res.headers.get("cf-mitigated", "").lower() == "challenge"
            if challenge or res.status_code in (401, 403, 503):
                check_access(url, BeautifulSoup(raw, "html.parser"), challenge)
            if res.is_redirect and "location" in res.headers:
                url = urljoin(url, res.headers["location"])
                continue
            res.raise_for_status()
            return url, raw, res.charset_encoding
        raise ValueError("重定向次数过多")

    def page(self, url):
        if self.browser and self.browser.matches(url):
            check_public(url)
            self.allowed_delay(url)
            return self.browser.page(url, self)
        return self.html_page(url)

    def html_page(self, url):
        url, raw, encoding = self.fetch(url, html=True)
        match = re.search(rb'charset\s*=\s*["\x27]?([\w-]+)', raw[:4096], re.I)
        enc = match[1].decode() if match else encoding or "utf-8"
        if enc.lower() in ("gb2312", "gbk"):
            enc = "gb18030"
        try:
            text = raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            text = raw.decode("gb18030" if enc.lower() == "utf-8" else "utf-8")
        return url, BeautifulSoup(text, "html.parser")
