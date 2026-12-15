from urllib.parse import urlsplit

from ..base import Adapter


class StandardEbooks(Adapter):
    name = "Standard Ebooks"
    hosts = ("standardebooks.org",)
    title = "title"
    back = 'a[href$="/text"]'
    links = "#toc a[href]"
    content = r"main[epub\:type]"
    remove = Adapter.remove + r', a[epub\:type~="noteref"]'
    next_list = next_body = ":not(*)"
    non_chapters = {"titlepage", "imprint", "colophon", "uncopyright"}

    def parse_book(self, url, soup):
        book = super().parse_book(url, soup)
        book["title"] = book["title"].removesuffix(" - Table of Contents")
        return book

    def chapter_links(self, url, soup):
        base = urlsplit(url)
        prefix = base.path.rstrip("/") + "/"
        for node, address, title in super().chapter_links(url, soup):
            target = urlsplit(address)
            if target.netloc != base.netloc or not target.path.startswith(prefix):
                continue
            if target.path.rstrip("/").rsplit("/", 1)[-1] not in self.non_chapters:
                yield node, address, title
