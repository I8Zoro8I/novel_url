import re
from urllib.parse import urlsplit, urljoin

from .challenge import check_access
from .heuristics import dynamic_shell
from .network import normal


def value(soup, selector, attr="content"):
    node = soup.select_one(selector)
    return (node.get(attr) or node.get_text(" ", strip=True)).strip() if node else ""


def link_url(node, base):
    href = (node.get("href") or "").strip()
    if href and not href.startswith("#"):
        try:
            return normal(href, base)
        except ValueError:
            return None


class Adapter:
    name = "通用静态目录"
    hosts = ()
    render_selector = None
    links = ("#list dd a, .listmain dd a, .chapter-list a, #chapter-list a, "
             "#chapterlist a, #chapterList a, #chapters a, .chapters a, [data-chapter]")
    content = "#content, #chaptercontent, #chapter-content, .chapter-content, .read-content, article"
    author = 'meta[property="og:novel:author"], meta[name="author"], .author, #info p'
    title = 'meta[property="og:novel:book_name"], h1, title'
    summary = 'meta[name="description"], #intro, .summary'
    cover = 'meta[property="og:image"], #fmimg img, .cover img'
    next_list = 'a[rel~="next"], a.next-page'
    next_body = "a.next-part"
    back = 'a[rel~="index"], a.catalog'
    remove = 'script, style, noscript, iframe, .ads, .advert, .ad, .navigation, button, nav, [hidden]'

    def identify(self, url):
        return not self.hosts or urlsplit(url).hostname in self.hosts

    def page(self, network, url):
        entry = urlsplit(url)
        url, soup = network.page(url)
        target = urlsplit(url)
        # Same-origin CAPTCHA redirects can contain short-lived challenge parameters.
        verification_url = entry.geturl() if (entry.scheme, entry.netloc) == (target.scheme, target.netloc) else url
        check_access(verification_url, soup)
        if self.render_selector or dynamic_shell(soup):
            from .render import render
            soup = render(network, url, soup, self.render_selector)
            check_access(url, soup)
        return url, soup

    def catalogue(self, url, soup):
        if any(address != url for _, address, _ in self.chapter_links(url, soup)):
            return url
        for node in soup.select(self.back):
            address = link_url(node, url)
            if address and address != url:
                return address
        for node in soup.select("a[href]"):
            label = re.sub(r"\s+", "", node.get_text())
            if re.fullmatch(r"(?:返回|回到|回)?(?:全部|章节|章節)?(?:目录|目錄|书页|書頁)|全部(?:章节|章節)", label):
                address = link_url(node, url)
                if address and address != url:
                    return address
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

    def chapter_links(self, url, soup):
        for node in soup.select(self.links):
            title = node.get_text(" ", strip=True)
            address = link_url(node, url)
            if title and address and address != url:
                yield node, address, title

    def parse_chapter_list(self, url, soup):
        for node, address, title in self.chapter_links(url, soup):
            yield dict(id=self.chapter_id(node, address), url=address, title=title)

    def catalogue_end(self, url, soup):
        return None

    def following_chapter(self, url, soup):
        return None

    def chapter_title(self, soup):
        title = value(soup, "h1")
        if not title:
            raise ValueError("未找到下一章标题")
        return title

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
