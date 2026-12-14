import ipaddress
import re
import socket
import time
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

AGENT = "NovelURL/1.0 (+https://github.com/I8Zoro8I/novel_url)"


def normal(url, base=""):
    u = urlsplit(urljoin(base, url.strip()))
    if (u.scheme not in ("https", "http") or not u.hostname or u.username is not None
            or "\\" in u.netloc or u.port not in (None, 80, 443)):
        raise ValueError("请输入公开的 HTTP(S) 目录或章节网址")
    q = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_")])
    return str(httpx.URL(urlunsplit((u.scheme, u.netloc.lower(), u.path or "/", q, ""))))


def check_public(url):
    for addr in socket.getaddrinfo(urlsplit(url).hostname, None):
        ip = ipaddress.ip_address(addr[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError("不允许访问本地或保留地址")


class Network:
    def __init__(self):
        self.client = httpx.Client(timeout=20, headers={"User-Agent": AGENT}, trust_env=False)
        self.rules = {}
        self.last = 0

    def close(self):
        self.client.close()

    def request(self, url, delay):
        for attempt in range(3):
            check_public(url)
            time.sleep(max(0, self.last + delay - time.monotonic()))
            self.last = time.monotonic()
            try:
                with self.client.stream("GET", url) as res:
                    if res.status_code in (502, 503, 504) and attempt < 2:
                        time.sleep(2 ** attempt)
                        continue
                    buf = bytearray()
                    for chunk in res.iter_bytes(65536):
                        buf.extend(chunk)
                        if len(buf) > 8_000_000:
                            raise ValueError("页面过大")
                    return res, bytes(buf)
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)

    def fetch(self, url):
        for _ in range(6):
            url = normal(url)
            base = urljoin(url, "/robots.txt")
            if base not in self.rules:
                res, raw = self.request(base, 1)
                if res.status_code not in (404, 410):
                    res.raise_for_status()
                rule = RobotFileParser()
                rule.parse(raw.decode("utf8", "ignore").splitlines() if res.is_success else [])
                self.rules[base] = rule
            rule = self.rules[base]
            if not rule.can_fetch(AGENT, url):
                raise ValueError("网站 robots.txt 禁止访问")
            res, raw = self.request(url, max(1, rule.crawl_delay(AGENT) or 0))
            if res.is_redirect and "location" in res.headers:
                url = urljoin(url, res.headers["location"])
                continue
            res.raise_for_status()
            return url, raw, res.charset_encoding
        raise ValueError("重定向次数过多")

    def page(self, url):
        url, raw, encoding = self.fetch(url)
        match = re.search(rb'charset\s*=\s*["\x27]?([\w-]+)', raw[:4096], re.I)
        enc = match[1].decode() if match else encoding or "utf-8"
        if enc.lower() in ("gb2312", "gbk"):
            enc = "gb18030"
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
        return url, BeautifulSoup(text, "html.parser")
