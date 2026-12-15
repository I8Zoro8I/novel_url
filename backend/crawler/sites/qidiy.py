import re
from urllib.parse import urlsplit

from ..base import Adapter
from ..network import normal


BOOK_PATH = re.compile(r"/book/(\d+)(?:_\d+/?|/(?:\d+(?:/\d+)?\.html)?)?")


class Qidiy(Adapter):
    name = "启迪小说"
    hosts = ("www.qidiy.com", "qidiy.com")
    links = "a[href]"
    content = "#content"
    next_list = ".listpage .right a[href]"
    next_body = '.section-opt a[href$=".html"]:-soup-contains("下一页")'
    summary = 'meta[property="og:description"]'

    def identify(self, url):
        return super().identify(url) and BOOK_PATH.fullmatch(urlsplit(url).path) is not None

    def catalogue(self, url, soup):
        book = BOOK_PATH.fullmatch(urlsplit(url).path)[1]
        return normal(f"/book/{book}/", url)

    def chapter_links(self, url, soup):
        lists = soup.select(".section-box .section-list")
        if not lists:
            return
        book = BOOK_PATH.fullmatch(urlsplit(url).path)
        if not book:
            return
        chapter = re.compile(rf"/book/{book[1]}/\d+\.html")
        source = urlsplit(url)
        for node, address, title in super().chapter_links(url, lists[-1]):
            target = urlsplit(address)
            if target.netloc == source.netloc and chapter.fullmatch(target.path):
                yield node, address, title

    def parse_chapter(self, soup):
        text = super().parse_chapter(soup)
        return "\n".join(line for line in text.splitlines()
                         if line != "（本章未完，请点击下一页继续阅读）")
