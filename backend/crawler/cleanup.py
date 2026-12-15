"""Remove high-confidence promotional inserts without dropping the surrounding paragraph."""
import re
from urllib.parse import urlsplit

from .heuristics import INCOMPLETE

DOMAIN = re.compile(r"(?<![a-z0-9_@/.-])(?:www\.)?[a-z0-9-]{2,40}\.(?:com|net|org|cn)(?![a-z0-9_./-])", re.I)
WATERMARK = re.compile(r"(?:xs[wz]?|book|shu(?:wu|ku)?|wenxue|yuedu|xiaoshuo|zw[wz]?|wxw?|txt)\d*\.", re.I)
APP = re.compile(r"来自[“「][^”」\n]{1,20}[”」]免费看书APP，[^。！？\n]{1,100}[。！？]")
SLOGAN = re.compile(
    r"独家首发|诚意奉献|参与讨论|抢先更新|全网热读|连载中|随身图书馆|"
    r"追更，从未|让阅读，永远|翻开下一页，就是|等你翻开|好书永不|沉浸其中|亲推：|携新作"
)


class Cleaner:
    def __init__(self, book):
        self.host = (urlsplit(book["url"]).hostname or "").removeprefix("www.")
        title = re.escape(book["title"])
        author = re.escape(book.get("author") or "")
        self.app = re.compile(title + APP.pattern)
        starts = [
            r"这不是广告", r"书友热议：[^。！？\n]{1,40}？", r"高能章节[^。！？\n]{1,80}更新！立即阅读",
            r"每日必访", r"追书不迷路", r"(?:喜欢|爱)[^。！？\n]{1,15}小说？",
            r"书荒？", r"急！剧情重大转折！", r"最新章引爆剧情！", r"最新剧情：", r"系统为您匹配了", r"深挖",
            r"您收到了一个新的章节更新", r"指尖一点https?://", r"最新章节已就位！",
            r"免费读全本", r"正在阅读：第", r"点击https?://", r"我们为您推荐了", r"探索.{1,8}小说",
            r"无论何时何地，", r"记住我们的域名", r"书友都在", r"全网热读", r"跟随.{1,16}的笔触",
            r"正在[\u4e00-\u9fff]{1,8}小说阅读", r"专业的小说网站", r"《" + title + r"》",
            r"收藏(?:https?://|" + re.escape(self.host) + ")",
            r"(?:将|上)?" + re.escape(self.host) + r"(?=[，(（])",
            r"[\u4e00-\u9fff]{2,5}小说(?=[，(（—])",
        ]
        if author:
            starts.append(r"(?:作者|大神)?" + author + r"(?:诚意奉献|携|亲推|新作来袭|说：欢迎到)")
        self.start = re.compile(r"(?:^|(?<=[。！？…”】；，]))(?:" + "|".join(starts) + ")")

    def clean_line(self, line):
        line = self.app.sub("", line)
        if "小说" in line or self.host in line or "APP" in line:
            for match in reversed(list(self.start.finditer(line))):
                start = match.start()
                stop = re.search(r"[。！？]|$", line[match.end():])
                end = match.end() + stop.end()
                fragment = line[start:end]
                if len(fragment) > 180:
                    continue
                if (self.host in fragment or ("小说" in fragment and SLOGAN.search(fragment))
                        or ("APP" in fragment and "下载安装" in fragment)):
                    line = line[:start] + line[end:]
        # Only strip standalone domains or bare watermarks glued to paragraph edges.
        def watermark(match):
            if (match.start() == 0 or match.end() == len(line)) and (
                    match[0].removeprefix("www.") == self.host or WATERMARK.search(match[0])):
                return ""
            return match[0]

        return DOMAIN.sub(watermark, line).strip()

    def __call__(self, text):
        if INCOMPLETE.search(text) and len(text.splitlines()) < 2:
            raise ValueError("网页仅显示转码提示，请检查原网页")
        lines = [self.clean_line(line) for line in text.splitlines()]
        result = "\n".join(line for line in lines if line)
        if len(result) < 2:
            raise ValueError("清理后正文为空")
        return result
