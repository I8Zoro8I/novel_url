import tempfile
import unittest

from bs4 import BeautifulSoup

from backend.crawler.engine import Engine
from backend.storage import Store


BOOK = "https://www.mopbook.com/book/TEST.html"


class MopbookDownloads(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        self.engine = Engine(self.store, lambda: self)
        self.addCleanup(self.engine.close)
        self.calls = []
        self.next_chapter = "/book/TEST-2.html"

    def close(self):
        pass

    def page(self, url):
        self.calls.append(url)
        if url == BOOK:
            html = """
                <h1>样书</h1>
                <meta property="og:novel:latest_chapter_url" content="http://www.mopbook.com/book/TEST-2.html">
                <div class="direBox">
                  <div class="direList"><div class="name"><a href="TEST-2.html">最新推荐</a></div></div>
                  <div class="chapter_list"><div class="name"><a href="TEST-1.html">第一章</a></div></div>
                </div>
            """
        elif url.endswith("TEST-1.html"):
            html = """
                <h1>第一章</h1><div class="content font18"><p>第一段</p></div>
                <div class="btnW"><a href="TEST-1-2.html">下一页 »</a></div>
            """
        elif url.endswith("TEST-1-2.html"):
            html = f"""
                <div class="content font18"><p>第二段</p></div>
                <div class="btnW"><a href="{self.next_chapter}">下一章 »</a></div>
            """
        elif url.endswith("TEST-2.html"):
            html = """
                <h1>第二章</h1><div class="content font18"><p>末章正文</p></div>
                <div class="btnW"><a href="TEST-3.html">下一章 »</a></div>
            """
        else:
            self.fail(f"Unexpected URL: {url}")
        return url, BeautifulSoup(html, "html.parser")

    def download_book(self):
        job = self.engine.submit(BOOK)
        self.engine.pool.submit(lambda: None).result(timeout=5)
        return self.store.one("SELECT * FROM jobs WHERE id=?", job)

    def test_follows_existing_chapter_links_to_published_end(self):
        task = self.download_book()
        self.assertEqual((task["state"], task["done"], task["total"]), ("complete", 2, 2))
        self.assertEqual([url.rsplit("/", 1)[1] for url in self.calls],
                         ["TEST.html", "TEST-1.html", "TEST-1-2.html", "TEST-2.html"])
        rows = self.store.rows("SELECT title,sha FROM chapters ORDER BY pos")
        self.assertEqual([r["title"] for r in rows], ["第一章", "第二章"])
        self.assertEqual(self.store.read(rows[0]["sha"]), "第一段\n第二段")
        self.calls.clear()
        self.assertEqual(self.download_book()["done"], 2)
        self.assertEqual(self.calls, [BOOK])

    def test_missing_or_unrelated_next_chapter_does_not_publish_partial_book(self):
        for next_chapter in ("#", "https://other.example/book/TEST-2.html", "/book/TEST-1.html"):
            with self.subTest(next_chapter=next_chapter), self.assertLogs("novel", level="ERROR"):
                self.next_chapter = next_chapter
                task = self.download_book()
                self.assertEqual(task["state"], "failed")
                self.assertIn("到达站点末章前", task["error"])
                self.assertFalse(self.store.rows("SELECT * FROM books"))
