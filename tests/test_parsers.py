import os
import unittest
from bs4 import BeautifulSoup
from backend.crawler.engine import discover, pages
from backend.crawler.network import normal, check_public
from backend.crawler.registry import configure


class Pages:
    def __init__(self, bodies):
        self.bodies = bodies

    def page(self, url):
        return url, BeautifulSoup(self.bodies[url.split("/")[-1]], "html.parser")


class ParserTests(unittest.TestCase):
    def tearDown(self):
        configure([])

    def test_guwen(self):
        net = Pages({
            "ch": '<a href="/guwen/book_a.aspx">目录</a>',
            "book_a.aspx": '<title>站点</title><h1>小说</h1><div class="book-tag"><span>作者甲</span></div>'
                           '<div class="bookcont"><a href="bookv_8.aspx">第一回</a></div>'
        })
        site, book, chapters = discover(net, "https://www.gushiwen.cn/ch")
        self.assertEqual((book["title"], book["author"]), ("小说", "作者甲"))
        self.assertEqual(len(chapters), 1)

    def test_custom_and_pagination(self):
        configure([dict(host="site.example", links=".toc a", content=".body", title=".name")])
        net = Pages({
            "catalog": '<div class="name">小说</div><div class="toc"><a href="a">一</a></div>'
                       '<a rel="next" href="second"></a>',
            "second": '<div class="toc"><a href="b">二</a></div>',
            "a": '<div class="body">第一段</div><a href="more" class="next-part"></a>',
            "more": '<div class="body">第二段</div>'
        })
        site, book, chapters = discover(net, "https://site.example/catalog")
        self.assertEqual(len(chapters), 2)
        first = site.page(net, chapters[0]["url"])
        parts = [site.parse_chapter(p) for _,p in pages(site,net,first,site.next_body,lambda:None,8)]
        self.assertEqual(parts, ["第一段","第二段"])

    def test_generic_chapter_entry_and_catalogue_variants(self):
        for entry in ("chapter-list", "chapterlist", "chapterList"):
            with self.subTest(entry=entry):
                net = Pages({
                    "first.html": '<a class="catalog" href="#">菜单</a>'
                                  '<a href="/book/42/index.html"><span>返回</span> 章節目錄</a>'
                                  '<div id="chapter-content">第一段<br>第二段</div>',
                    "index.html": f'<h1>静态小说</h1><ul id="{entry}">'
                                  '<li><a href="http://books.example:bad/x">坏链接</a></li>'
                                  '<li><a href="#latest">最新章节</a></li>'
                                  '<li><a href="javascript:void(0)">展开目录</a></li>'
                                  '<li><a href="./first.html">第一章</a></li>'
                                  '<li><a href="/book/42/second.html">第二章</a></li></ul>',
                })
                base = "https://books.example/book/42/"
                site, book, chapters = discover(net, base + "first.html")
                self.assertEqual(book["url"], base + "index.html")
                self.assertEqual([c["url"] for c in chapters],
                                 [base + "first.html", base + "second.html"])
                _, soup = site.page(net, chapters[0]["url"])
                self.assertEqual(site.parse_chapter(soup), "第一段\n第二段")

    def test_standard_ebooks_entries_share_catalogue(self):
        path = "/ebooks/jane-austen/pride-and-prejudice"
        base = "https://standardebooks.org" + path
        toc = f'<a href="{path}/text">Table of contents</a>'
        net = Pages({
            "pride-and-prejudice": "<h1>Pride and Prejudice</h1>" + toc,
            "text": '<title>Pride and Prejudice - Table of Contents</title><nav id="toc">'
                    '<a href="text/titlepage">Titlepage</a><a href="text/chapter-1">I</a>'
                    '<a href="text/chapter-2">II</a>'
                    '<a href="https://example.com/ebooks/jane-austen/pride-and-prejudice/text/chapter-3">'
                    'Other edition</a><a href="text/uncopyright">Uncopyright</a></nav>',
            "chapter-1": toc + '<main epub:type="bodymatter z3998:fiction">'
                         '<p>First paragraph<a epub:type="noteref">1</a>.</p>'
                         '<p>Second paragraph.</p></main>',
        })
        _, canonical, _ = discover(net, base + "/text")
        for entry in (base, base + "/text", base + "/text/chapter-1"):
            with self.subTest(entry=entry):
                site, book, chapters = discover(net, entry)
                self.assertEqual((book["title"], book["id"]), ("Pride and Prejudice", canonical["id"]))
                self.assertEqual([c["title"] for c in chapters], ["I", "II"])
                _, soup = site.page(net, chapters[0]["url"])
                self.assertEqual(site.parse_chapter(soup), "First paragraph.\nSecond paragraph.")

    def test_qidiy_catalogue_and_chapter_pagination(self):
        base = "https://www.qidiy.com"
        book = "/book/109862"
        ch = book + "/123.html"
        header = '<form class="topbar-login"><input type="password"></form>'
        catalogue = (
            '<meta property="og:novel:book_name" content="测试小说">'
            '<meta property="og:novel:author" content="作者甲">'
            f'<div class="section-box"><ul class="section-list"><li><a href="{book}/124.html">'
            '最新章节</a></li></ul></div>'
        )
        more = book + "/123/2.html"
        bodies = {
            book + "/": catalogue + f'<div class="section-box"><ul class="section-list"><li><a href="{ch}">'
                      '第一章</a></li></ul></div><div class="listpage"><span class="right">'
                      f'<a href="{book}_2/">下一页</a></span></div>',
            book + "_2/": catalogue + f'<div class="section-box"><ul class="section-list"><li>'
                        f'<a href="{book}/124.html">第二章</a></li></ul></div>',
            ch: f'<div class="section-opt"><a href="{more}">下一页</a></div>'
                '<div id="content">模拟正文上半页<br>（本章未完，请点击下一页继续阅读）</div>',
            more: f'<div class="section-opt"><a href="{book}/124.html">下一章</a></div>'
                  '<div id="content">模拟正文下半页</div>',
        }

        class QidiyPages:
            def page(self, url):
                return url, BeautifulSoup(header + bodies[url.removeprefix(base)], "html.parser")

        net = QidiyPages()
        for entry in (book + "/", book + "_2/", ch, more):
            with self.subTest(entry=entry):
                site, info, chapters = discover(net, base + entry)
                self.assertEqual((info["url"], info["title"], info["author"]),
                                 (base + book + "/", "测试小说", "作者甲"))
                self.assertEqual([c["title"] for c in chapters], ["第一章", "第二章"])
                first = site.page(net, chapters[0]["url"])
                parts = pages(site, net, first, site.next_body, lambda: None, 5)
                self.assertEqual([site.parse_chapter(s) for _, s in parts], ["模拟正文上半页", "模拟正文下半页"])

    def test_restricted(self):
        with self.assertRaises(ValueError):
            check_public("http://127.0.0.1/")
        with self.assertRaises(ValueError):
            normal("file:///secret")
        with self.assertRaises(ValueError):
            discover(Pages({"a": "<title>验证码</title>"}), "https://site.example/a")

    @unittest.skipUnless(os.getenv("TEST_RENDER"), "optional Edge rendering")
    def test_render(self):
        from backend.crawler.render import render
        html = '<script>document.body.innerHTML="<article>网页正文</article>"</script>'
        soup = BeautifulSoup("<body>"+html+"</body>", "html.parser")
        page = render(None, "https://site.example/book", soup, "article")
        self.assertEqual(page.article.text, "网页正文")
