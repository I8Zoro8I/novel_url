import tempfile
import time
import unittest
from pathlib import Path

from bs4 import BeautifulSoup
from backend.crawler.engine import Engine, discover
from backend.storage import Store

URL = "https://books.example/catalog"


class Fake:
    def __init__(self):
        self.items = [1, 2, 3]
        self.fail = set()
        self.calls = []
        self.rename = ""
        self.extra = {}
        self.delay = 0

    def close(self):
        pass

    def page(self, url):
        self.calls.append(url)
        n = url.split("/")[-1]
        if n == "catalog":
            html = '<title>站名</title><h1>山海</h1><div class="chapter-list">'
            for i in self.items:
                html += f'<a href="/{i}" data-id="{i}">{self.rename}第{i}章</a>'
            html += "</div>"
        else:
            time.sleep(self.delay)
            if int(n) in self.fail:
                raise ConnectionError("断网")
            body = self.extra.get(int(n), n)
            html = f'<a rel="index" href="/catalog">目录</a><article>正文{body}<script>bad()</script><br>下段</article>'
        return url, BeautifulSoup(html, "html.parser")


class Downloads(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.net = Fake()
        self.engine = Engine(self.store, lambda: self.net)
        self.addCleanup(self.engine.close)

    def run_job(self, url=URL, fresh=False):
        i = self.engine.submit(url, fresh)
        self.engine.pool.submit(lambda: None).result(timeout=60)
        return self.store.one("SELECT * FROM jobs WHERE id=?", i)

    def test_incremental(self):
        self.assertEqual(self.run_job(URL.replace("catalog", "1"))["state"], "complete")
        self.net.items = [3, 4, 4, 1]
        self.net.rename = "卷二"
        self.net.calls.clear()
        self.run_job()
        self.assertEqual(self.net.calls, [URL, URL.replace("catalog", "4")])
        book = self.store.one("SELECT * FROM books")
        self.assertEqual((book["total"], book["title"]), (3, "山海"))
        path = self.store.root / "exports" / book["version"]
        for ext in ("txt", "html"):
            text = (path / ("book." + ext)).read_text("utf8")
            self.assertLess(text.index("卷二第3章"), text.index("卷二第4章"))
            self.assertNotIn("正文2", text)
            self.assertNotIn("bad()", text)
        self.net.calls.clear()
        self.run_job()
        self.assertEqual(self.net.calls, [URL])

    def test_resume(self):
        self.run_job()
        before = self.store.one("SELECT * FROM books")
        self.net.items += [4, 5, 6]
        self.net.fail.add(5)
        with self.assertLogs("novel", level="ERROR"):
            job = self.run_job()
        self.assertEqual(job["state"], "failed")
        self.assertEqual(before, self.store.one("SELECT * FROM books"))
        self.net.fail.clear()
        self.net.calls.clear()
        self.engine.control(job["id"], "resume")
        self.engine.pool.submit(lambda: None).result()
        self.assertEqual(self.net.calls, [URL.replace("catalog", "5")])
        self.assertEqual(self.store.one("SELECT total FROM books")["total"], 6)

    def test_pause_cancel(self):
        self.net.delay = .1
        i = self.engine.submit(URL)
        self.assertEqual(self.engine.submit(URL), i)
        time.sleep(.05)
        self.engine.control(i, "pause")
        self.engine.pool.submit(lambda: None).result()
        self.assertEqual(self.store.one("SELECT state FROM jobs")["state"], "paused")
        self.engine.control(i, "resume")
        self.engine.control(i, "cancel")
        self.engine.pool.submit(lambda: None).result()
        self.assertEqual(self.store.rows("SELECT * FROM books"), [])

    def test_content_duplicate_and_damage(self):
        self.net.extra[3] = "2"
        self.run_job()
        self.assertEqual(self.store.one("SELECT total FROM books")["total"], 3)
        self.assertEqual(self.store.one("SELECT COUNT(DISTINCT sha) AS n FROM chapters")["n"], 2)
        sha = self.store.one("SELECT sha FROM chapters WHERE pos=0")["sha"]
        (self.store.root / "objects" / sha).write_bytes(b"broken")
        self.run_job()
        self.assertIn("正文1", self.store.read(sha))
        self.net.calls.clear()
        self.run_job(fresh=True)
        self.assertEqual(len(self.net.calls), 4)

    def test_invalid_cached_promotion_requires_fetch(self):
        self.run_job()
        ch = self.store.one("SELECT * FROM chapters WHERE pos=1")
        self.store.stage(ch["book"], ch, "fakebook.com", 1)
        self.net.calls.clear()
        self.assertEqual(self.run_job()["state"], "complete")
        self.assertEqual(self.net.calls, [URL, URL.replace("catalog", "2")])

    def test_errors_do_not_log_redirect_parameters(self):
        def fail(url):
            raise ValueError("failed https://books.example/captcha?key=private")

        self.net.page = fail
        with self.assertLogs("novel", level="ERROR") as logs:
            job = self.run_job()
        self.assertNotIn("private", job["error"] + str(logs.output))
