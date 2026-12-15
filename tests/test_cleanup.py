import unittest

from backend.crawler.cleanup import Cleaner


class CleanTests(unittest.TestCase):
    def setUp(self):
        self.clean = Cleaner(dict(url="https://www.books.example/book/1", title="水山", author="云"))

    def test_inline_insert(self):
        text = ("“今夜，云诚意奉献《水山》，示例小说独家首发！我们出发。”\n"
                "前文。高能章节第6章 溪谷更新！立即阅读：https://www.books.example/6。后文。\n"
                "水山来自“示例书库”免费看书APP，下载后看书！\n"
                "shuwu.com\n下文。booksxsw.com")
        self.assertEqual(self.clean(text), "“今夜，我们出发。”\n前文。后文。\n下文。")

    def test_preserve_dialogue_and_links(self):
        text = ("“这不是广告，是我收藏的一本小说。”\n读者来信：test@book.com\n参考 https://other.example/books/1\n"
                "example.org\n他的小说，阅读起来很有趣。\n《水山》是她最喜欢的小说。\n"
                "“我喜欢这本小说，翻开它就能沉浸在故事里。”")
        self.assertEqual(self.clean(text), text)

    def test_advert_only_is_not_a_chapter(self):
        with self.assertRaises(ValueError):
            self.clean("fakebook.com")

    def test_original_warning_is_preserved_alongside_real_text(self):
        warning = "当前浏览器转码失败：请退出“阅读模式”显示完整内容。"
        with self.assertRaisesRegex(ValueError, "仅显示转码提示"):
            self.clean(warning)
        self.assertEqual(self.clean("第一段\n" + warning), "第一段\n" + warning)
