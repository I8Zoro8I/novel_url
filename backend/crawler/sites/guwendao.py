from urllib.parse import urlsplit
from ..base import Adapter


class Guwen(Adapter):
    name = "古文岛 · 古籍"
    hosts = ("www.gushiwen.cn", "www.guwendao.net", "www.gushiwen.org")
    links = '.bookcont a[href*="bookv_"]'
    content = 'div[id^="zhengwen"] .contson'
    author = ".book-tag span"
    back = 'a[href*="/guwen/book_"]'
    next_list = "a.next-page"

    def chapter_id(self, node, url):
        return urlsplit(url).path.split("bookv_")[-1].split(".")[0]
