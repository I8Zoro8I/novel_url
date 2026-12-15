import re
from urllib.parse import urlsplit

from ..base import Adapter, link_url, value
from ..network import normal


BOOK_PATH = re.compile(r"/book/([a-z0-9]+)(?:-(\d+)(?:-(\d+))?)?\.html", re.I)


class Mopbook(Adapter):
    name = "猫扑小说"
    hosts = ("www.mopbook.com", "mopbook.com")
    links = ".direBox .chapter_list .name a[href]"
    content = ".content.font18"
    next_body = '.btnW a[href$=".html"]:-soup-contains("下一页")'
    summary = 'meta[property="og:description"]'

    def identify(self, url):
        return super().identify(url) and BOOK_PATH.fullmatch(urlsplit(url).path) is not None

    def catalogue(self, url, soup):
        book = BOOK_PATH.fullmatch(urlsplit(url).path)[1]
        return normal(f"/book/{book}.html", url)

    def chapter_url(self, address, url):
        source, target = urlsplit(url), urlsplit(address)
        book, chapter = BOOK_PATH.fullmatch(source.path), BOOK_PATH.fullmatch(target.path)
        if (target.netloc == source.netloc and book and chapter and chapter[1] == book[1]
                and chapter[2] and not chapter[3]):
            return normal(target.path, url)

    def chapter_links(self, url, soup):
        for node, address, title in super().chapter_links(url, soup):
            chapter = self.chapter_url(address, url)
            if chapter:
                yield node, chapter, title

    def catalogue_end(self, url, soup):
        published = value(soup, 'meta[property="og:novel:latest_chapter_url"]')
        end = self.chapter_url(normal(published, url), url) if published else None
        if not end:
            raise ValueError("猫扑目录未提供有效的末章链接，无法确认整本书完整")
        return end

    def following_chapter(self, url, soup):
        link = soup.select_one('.btnW a[href$=".html"]:-soup-contains("下一章")')
        address = link_url(link, url) if link else None
        return self.chapter_url(address, url) if address else None
