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
