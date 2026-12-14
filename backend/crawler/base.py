import re
from urllib.parse import urlsplit, urljoin

from .network import normal


def value(soup, selector, attr="content"):
    node = soup.select_one(selector)
    return (node.get(attr) or node.get_text(" ", strip=True)).strip() if node else ""


class Adapter:
    name = "通用静态目录"
    hosts = ()
    render_selector = None
    links = "#list dd a, .listmain dd a, .chapter-list a, #chapters a, .chapters a, [data-chapter]"
    content = "#content, #chaptercontent, .chapter-content, .read-content, article"
    author = 'meta[property="og:novel:author"], meta[name="author"], .author, #info p'
    title = 'meta[property="og:novel:book_name"], h1, title'
    summary = 'meta[name="description"], #intro, .summary'
    cover = 'meta[property="og:image"], #fmimg img, .cover img'
    next_list = 'a[rel="next"], a.next-page'
    next_body = "a.next-part"
    back = 'a[rel="index"], a.catalog'
    remove = 'script, style, noscript, iframe, .ads, .advert, .ad, .navigation, button, nav, [hidden]'

    def identify(self, url):
        return not self.hosts or urlsplit(url).hostname in self.hosts

    def page(self, network, url):
        url, soup = network.page(url)
        if (soup.select_one('input[type="password"], #captcha, .paywall') or
                re.search("验证码|登录后阅读|付费阅读|Just a moment|Access Denied", value(soup, "title"), re.I)):
            raise ValueError("遇到访问限制，已停止")
        if self.render_selector:
            from .render import render
            soup = render(network, url, soup, self.render_selector)
        return url, soup

    def catalogue(self, url, soup):
        if soup.select_one(self.links):
            return url
        node = soup.select_one(self.back) or next((a for a in soup.select("a[href]")
            if re.fullmatch(r"(返回|章节|全部|回到)?(目录|目錄|书页)", a.get_text(strip=True))), None)
        if node:
            return normal(node["href"], url)
        raise ValueError("未找到目录，请提供目录网址或添加站点规则")

    def parse_book(self, url, soup):
        title = value(soup, self.title)
        if self.title == Adapter.title:
            title = value(soup, 'meta[property="og:novel:book_name"]') or value(soup, "h1") or title
        if not title:
            raise ValueError("未找到书名")
        image = soup.select_one(self.cover)
        cover = (image.get("content") or image.get("src")) if image else ""
        return dict(title=title, author=re.sub(r"^作\s*者[：:\s]+", "", value(soup, self.author)),
                    cover=urljoin(url, cover) if cover else "", summary=value(soup, self.summary)[:3000],
                    site=urlsplit(url).hostname)

    def chapter_id(self, node, url):
        return node.get("data-id") or url

    def parse_chapter_list(self, url, soup):
        for node in soup.select(self.links):
            title = node.get_text(" ", strip=True)
            href = node.get("href") or ""
            if not title or not href or href.startswith(("#", "javascript:", "mailto:")):
                continue
            address = normal(href, url)
            yield dict(id=self.chapter_id(node, address), url=address, title=title)

    def parse_chapter(self, soup):
        node = soup.select_one(self.content)
        if not node:
            raise ValueError("未找到正文")
        for tag in node.select(self.remove):
            tag.decompose()
        for br in node.select("br"):
            br.replace_with("\n")
        for p in node.select("p, div"):
            p.insert_before("\n")
        text = "\n".join(line.strip() for line in node.get_text().splitlines() if line.strip())
        if len(text) < 2 or re.search("登录后阅读|请先登录|请输入验证码|购买本章|本章为VIP|订阅后阅读", text):
            raise ValueError("正文为空或受限")
        return text

    def get_latest_chapter(self, chapters):
        return chapters[-1]["title"]
