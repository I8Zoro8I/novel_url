import unittest
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from backend.crawler.engine import discover, pages
from backend.crawler.generic import Generic
from backend.crawler.registry import choose


BOOK = "https://m.1024txt.com/book/153821/"
CATALOG = "https://m.1024txt.com/info/153821/"
FIRST = "https://m.1024txt.com/book/153821/100001.html"


class Pages:
    def __init__(self):
        self.calls = []

    def page(self, url):
        self.calls.append(url)
        path = urlsplit(url).path
        if path == "/book/153821/":
            return url, BeautifulSoup("""
                <meta property="og:novel:book_name" content="样本书">
                <a href="/book/153821/100002.html">最新章节</a>
            """, "html.parser")
        if path == "/info/153821/":
            return url, BeautifulSoup("""
                <h1>样本书</h1><ul id="listsss">
                  <li id="chapter"><a href="/book/153821/100001.html">第一章</a></li>
                  <li id="chapter"><a href="/book/153821/100002.html">第二章</a></li>
                </ul>
            """, "html.parser")
        if path.endswith("100001.html"):
            return url, BeautifulSoup("""
                <h1 class="headline">第一章 标题</h1>
                <div id="txt" class="content">
                  <p>第一章 标题(1/2)</p>
                  <p>第一段</p><center>本章还未完，请点击下一页继续阅读</center>
                </div>
                <div class="pager"><a type="next" href="/book/153821/100001_2.html">下一页</a></div>
            """, "html.parser")
        if path.endswith("100001_2.html"):
            return url, BeautifulSoup("""
                <div id="txt" class="content"><p>第二段</p></div>
                <div class="pager"><a type="next" href="/book/153821/100002.html">下一章</a></div>
            """, "html.parser")
        raise AssertionError(f"Unexpected URL: {url}")


class RanwenTests(unittest.TestCase):
    def setUp(self):
        self.site = choose(BOOK)
        self.net = Pages()

    def test_mobile_entry_resolves_full_catalog(self):
        site, book, chapters = discover(self.net, BOOK)
        self.assertIsInstance(site, Generic)
        self.assertEqual(book["title"], "样本书")
        self.assertEqual(book["url"], CATALOG)
        self.assertEqual([chapter["url"] for chapter in chapters], [
            "https://m.1024txt.com/book/153821/100001.html",
            "https://m.1024txt.com/book/153821/100002.html",
        ])

    def test_chapter_page_navigation_and_content(self):
        first = self.site.page(self.net, FIRST)
        result = list(pages(self.site, self.net, first, self.site.next_body, lambda: None, 80))
        self.assertEqual(len(result), 2)
        self.assertEqual([self.site.parse_chapter(soup) for _, soup in result],
                         ["第一段", "第二段"])

    def test_catalog_filters_foreign_books_and_inner_pages(self):
        soup = BeautifulSoup("""
            <ul id="listsss">
              <li id="chapter"><a href="/book/153821/100001.html">第一章</a></li>
              <li id="chapter"><a href="/book/153821/100001_2.html">章内页</a></li>
              <li id="chapter"><a href="/book/999/100002.html">别的书</a></li>
            </ul>
        """, "html.parser")
        self.assertEqual(len(list(self.site.parse_chapter_list(CATALOG, soup))), 1)
        self.assertEqual(self.site.catalogue(FIRST, soup), CATALOG)

    def test_missing_chapter_page_link_is_not_silent_truncation(self):
        soup = BeautifulSoup("""
            <h1 class="headline">第一章</h1>
            <div id="txt" class="content"><p>第一章(1/2)</p><p>第一段</p></div>
        """, "html.parser")
        with self.assertRaisesRegex(ValueError, "未找到章内下一页"):
            list(pages(self.site, self.net, (FIRST, soup), self.site.next_body, lambda: None, 80))

    def test_series_number_in_title_is_not_a_page_count(self):
        title = "第631章 故事（1/7）"
        for page in (1, 3):
            soup = BeautifulSoup(f"<h1>{title}</h1><div id='txt'>{title}({page}/3)</div>", "html.parser")
            if page == 3:
                self.assertFalse(self.site.next_page(FIRST, soup, "chapter"))
            else:
                with self.assertRaisesRegex(ValueError, "未找到章内下一页"):
                    self.site.next_page(FIRST, soup, "chapter")

    def test_next_chapter_label_can_point_to_same_chapter_page(self):
        soup = BeautifulSoup("""
            <h1>第一章 标题</h1>
            <div id="txt"><p>第一章 标题(2/3)</p><p>第二段</p></div>
            <a id="next" href="/book/153821/100001_3.html">下一章</a>
        """, "html.parser")
        self.assertEqual(self.site.next_page(
            "https://m.1024txt.com/book/153821/100001_2.html", soup, "chapter"),
            "https://m.1024txt.com/book/153821/100001_3.html")

    def test_one_character_tail_page(self):
        soup = BeautifulSoup("<h1>终章</h1><div id='txt'><p>终章(5/5)</p><p>。</p></div>", "html.parser")
        self.assertEqual(self.site.parse_chapter(soup), "。")
