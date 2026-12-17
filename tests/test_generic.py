import json
import os
import tempfile
import unittest

from bs4 import BeautifulSoup

from backend.crawler.engine import Engine, discover, pages
from backend.crawler.generic import Generic
from backend.crawler.registry import choose, configure
from backend.storage import Store


BASE = "https://unregistered.example"
BOOK = BASE + "/novel"
TOC = BASE + "/novel/contents"


class SamplePages:
    def __init__(self):
        self.calls = []

    def close(self):
        pass

    def page(self, url):
        self.calls.append(url)
        path = url.removeprefix(BASE)
        pages = {
            "/novel": """
                <meta property="og:title" content="山河纪">
                <meta name="author" content="作者甲">
                <meta name="description" content="从详情页取得的作品简介">
                <a href="/novel/contents">查看全部章节</a>
                <div class="recent"><a href="/novel/chapter/9">第九章 最新</a></div>
            """,
            "/novel/contents": """
                <script type="application/ld+json">
                  {"@type":"Book","name":"山河纪","author":{"name":"作者甲"},
                   "description":"结构化简介"}
                </script>
                <h1>章节目录</h1>
                <ul class="novel-index">
                  <li><a href="/novel/chapter/1">第一章 起</a></li>
                  <li><a href="/novel/chapter/2">第二章 行</a></li>
                </ul>
                <a rel="next" href="/novel/contents?page=2">下一页</a>
            """,
            "/novel/contents?page=2": """
                <ul class="novel-index">
                  <li><a href="/novel/chapter/3">第三章 终</a></li>
                </ul>
            """,
            "/novel/chapter/1": """
                <a rel="index" href="/novel/contents">目录</a>
                <h1>第一章 起</h1>
                <div class="story-body"><p>清晨的风穿过山谷，远处的城门缓缓打开。</p>
                <p>旅人收起地图，踏上新的旅程。</p>
                <div class="advertisement">推广内容</div></div>
            """,
            "/novel/chapter/2": """
                <a rel="index" href="/novel/contents">目录</a><h1>第二章 行</h1>
                <div class="story-body"><p>山路尽头有一条河，河面映着初升的太阳。</p></div>
            """,
            "/novel/chapter/3": """
                <a rel="index" href="/novel/contents">目录</a><h1>第三章 终</h1>
                <div class="story-body"><p>多年以后，他终于回到了故乡的城门前。</p></div>
            """,
        }
        return url, BeautifulSoup(pages[path], "html.parser")


class GenericParserTests(unittest.TestCase):
    def test_optional_assistant_only_receives_structure_once_per_field(self):
        class Unusual:
            def page(self, url):
                if url == BOOK:
                    html = '<h1>幻城</h1><menu id="entries"><a href="a">天</a><a href="b">地</a></menu>'
                else:
                    html = '<pre id="paragraph">陌生结构里的正文</pre>'
                return url, BeautifulSoup(html, "html.parser")

        calls = []

        def assistant(field, candidates):
            calls.append(field)
            self.assertNotIn("正文", str(candidates))
            return "#entries" if field == "catalogue" else "#paragraph"

        net = Unusual()
        store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        site, _, chapters = discover(net, BOOK, store=store, assistant=assistant)
        for ch in chapters:
            self.assertEqual(site.parse_chapter(net.page(ch["url"])[1]), "陌生结构里的正文")
        self.assertEqual(calls, ["catalogue", "body"])
        cached, _, chapters = discover(net, BOOK, store=store)
        self.assertEqual(cached.parse_chapter(net.page(chapters[0]["url"])[1]), "陌生结构里的正文")
        with self.assertRaises(ValueError):
            discover(net, BOOK, assistant=lambda *_: "a[href]")

    def test_missing_chapter_and_article_directory(self):
        page = BeautifulSoup("""<article><h1>江海</h1><ul>
          <li><a href="/one">第1章</a></li><li><a href="/three">第3章</a></li>
          <li><a href="/four">第4章</a></li></ul></article>""", "html.parser")
        site = Generic()
        self.assertEqual(site.catalogue(BOOK, page), BOOK)
        with self.assertLogs("novel", level="WARNING") as logs:
            site.order(list(site.parse_chapter_list(BOOK, page)))
        self.assertIn("第 2 章", logs.output[0])

    def test_stale_selector_matching_navigation_falls_back(self):
        configure([dict(host="unregistered.example", content=".old")])
        self.addCleanup(configure, [])
        page = BeautifulSoup("""<nav><div class="old">导航菜单</div></nav>
                              <article>实际正文</article>""", "html.parser")
        self.assertEqual(choose(BOOK).parse_chapter(page), "实际正文")

    def test_catalogue_and_chapter_restart_from_page_boundary(self):
        class Broken(SamplePages):
            failed = {TOC + "?page=2", BASE + "/novel/chapter/1?page=2"}

            def page(self, url):
                if url in self.failed:
                    self.failed.remove(url)
                    raise ConnectionError("temporary")
                if url.endswith("/1?page=2"):
                    self.calls.append(url)
                    return url, BeautifulSoup("<article>旅途的第二页</article>", "html.parser")
                address, soup = super().page(url)
                if url.endswith("chapter/1"):
                    soup.append(BeautifulSoup('<a href="?page=2">下一页</a>', "html.parser"))
                return address, soup

        net = Broken()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        for attempt in range(3):
            store = Store(folder)
            engine = Engine(store, lambda: net)
            self.addCleanup(engine.close)
            with self.assertLogs("novel", level="ERROR") if attempt < 2 else self.subTest("recovered"):
                if attempt == 0:
                    job = engine.submit(BOOK, fresh=True)
                else:
                    engine.control(job, "resume")
                engine.pool.submit(lambda: None).result(timeout=5)
            engine.close()
        self.assertEqual(net.calls.count(TOC), 1)
        self.assertEqual(net.calls.count(BASE + "/novel/chapter/1"), 1)
        self.assertEqual(net.calls[-1], BASE + "/novel/chapter/1?page=2")
        text = store.read(store.one("SELECT sha FROM chapters WHERE pos=0")["sha"])
        self.assertIn("清晨的风", text)
        self.assertTrue(text.endswith("旅途的第二页"))

    def test_prioritized_rules_and_stale_hints_fall_back(self):
        store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        configure([dict(host="unregistered.example", links=".old a", content="#missing")])
        self.addCleanup(configure, [])
        site, _, chapters = discover(SamplePages(), BOOK, store=store)
        self.assertEqual(len(chapters), 3)
        site.parse_chapter(SamplePages().page(chapters[0]["url"])[1])
        again = choose(BOOK, store)
        self.assertEqual(again.body_hint, "div.story-body")
        self.assertEqual(again.catalogue_hint, "ul.novel-index")
        text = again.parse_chapter(BeautifulSoup('<article id="revised">改版后的真正正文</article>', "html.parser"))
        self.assertEqual(text, "改版后的真正正文")
        self.assertEqual(choose(BOOK, store).body_hint, "#revised")
        self.assertIsNone(choose("https://other.example/novel", store).body_hint)

    def test_nested_recommendations_numeric_chapters_and_reverse_order(self):
        class Mixed:
            def page(self, url):
                return url, BeautifulSoup("""
                 <main><h1>星辰</h1>
                 <section class="latest"><ul><li><a href="/3">第三章</a></li></ul></section>
                 <div class="chapters"><a href="/3">3. 夜</a><a href="/2">2. 雨</a>
                 <a href="/1">1. 风</a><a href="http://unregistered.example/5">5. 异源</a>
                 <aside><a href="/wrong">第六章 其他小说</a></aside></div></main>""", "html.parser")
        _, _, chapters = discover(Mixed(), BOOK)
        self.assertEqual([c["url"] for c in chapters], [BASE + f"/{i}" for i in (1, 2, 3)])
        self.assertEqual([c["index"] for c in chapters], [0, 1, 2])

    @unittest.skipUnless(os.getenv("TEST_RENDER"), "optional Edge rendering")
    def test_render_ajax_catalogue_and_body(self):
        class Dynamic:
            def page(self, url):
                key = "catalogue" if url == BOOK else "body"
                return url, BeautifulSoup(f"""<body><div id="app"></div><script>
                    fetch('/ajax/{key}').then(r=>r.json()).then(d=>document.getElementById('app').innerHTML=d.html)
                    </script></body>""", "html.parser")

            def fetch(self, url, *, same_origin):
                html = ('<h1>云端</h1><ul><li><a href="/one">第一章</a></li></ul>'
                        if url.endswith("catalogue") else "<article>异步加载的正文</article>")
                return url, json.dumps(dict(html=html)).encode(), "utf8"

        net = Dynamic()
        site, book, chapters = discover(net, BOOK)
        self.assertEqual(book["title"], "云端")
        self.assertEqual(site.parse_chapter(site.page(net, chapters[0]["url"])[1]), "异步加载的正文")

    def test_unknown_domain_uses_generic_and_merges_detail_metadata(self):
        net = SamplePages()
        self.assertIsInstance(choose(BOOK), Generic)
        site, book, chapters = discover(net, BOOK)
        self.assertEqual(book["title"], "山河纪")
        self.assertEqual(book["author"], "作者甲")
        self.assertEqual(book["summary"], "从详情页取得的作品简介")
        self.assertEqual([c["title"] for c in chapters],
                         ["第一章 起", "第二章 行", "第三章 终"])
        self.assertEqual([c["index"] for c in chapters], [0, 1, 2])
        self.assertEqual(site.name, "自动识别")

    def test_generic_chapter_pagination_does_not_follow_next_chapter(self):
        site = Generic()
        page = BeautifulSoup("""
            <a rel="next" href="/chapter/2">下一章</a>
            <a class="next-part" href="/chapter/1-2">继续</a>
        """, "html.parser")
        self.assertEqual(site.next_page(BOOK, page, "chapter"), BASE + "/chapter/1-2")

    def test_numbered_directory_entry_returns_to_first_page_and_visits_each_page(self):
        root = BASE + "/books/42/"
        second = root + "index_2.html"
        third = root + "index_3.html"

        class Numbered:
            def page(self, url):
                number = {root: 1, second: 2, third: 3}[url]
                links = "".join(
                    f'<li class="{"active" if i == number else ""}"><a href="{target}">{i}</a></li>'
                    for i, target in enumerate((root, second, third), 1)
                    if abs(i - number) <= 1
                )
                return url, BeautifulSoup(f"""
                    <meta property="og:novel:read_url" content="{root}">
                    <meta property="og:novel:latest_chapter_url" content="{root}read-6.html">
                    <h1>星河</h1>
                    <ul class="chapter-list">
                        <li><a href="read-{2 * number - 1}.html">第{2 * number - 1}章</a></li>
                        <li><a href="read-{2 * number}.html">第{2 * number}章</a></li>
                    </ul>
                    <ul class="pagination">{links}<li><a aria-label="Next" href="{third}">»</a></li></ul>
                """, "html.parser")

        _, book, chapters = discover(Numbered(), second)
        self.assertEqual(book["original"], second)
        self.assertEqual(book["url"], root)
        self.assertEqual([c["url"] for c in chapters], [root + f"read-{i}.html" for i in range(1, 7)])

    def test_engine_persists_directory_snapshot_and_reuses_it_after_failure(self):
        class FailingPages(SamplePages):
            fail = True

            def page(self, url):
                if url.endswith("/chapter/2") and self.fail:
                    raise ConnectionError("temporary")
                return super().page(url)

        net = FailingPages()
        store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        engine = Engine(store, lambda: net)
        self.addCleanup(engine.close)
        with self.assertLogs("novel", level="ERROR"):
            job = engine.submit(BOOK)
            engine.pool.submit(lambda: None).result(timeout=5)
        row = store.one("SELECT state,snapshot FROM jobs WHERE id=?", job)
        self.assertEqual(row["state"], "failed")
        saved = json.loads(row["snapshot"])
        self.assertTrue(saved["complete"])
        self.assertEqual(len(saved["chapters"]), 3)
        net.calls.clear()
        net.fail = False
        engine.control(job, "resume")
        engine.pool.submit(lambda: None).result(timeout=5)
        self.assertEqual(store.one("SELECT state FROM jobs WHERE id=?", job)["state"], "complete")
        self.assertNotIn(TOC, net.calls)
        self.assertEqual(net.calls, [BASE + "/novel/chapter/2"])
