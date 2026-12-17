import logging
import re
from urllib.parse import urlsplit

from .base import Adapter, link_url, value
from .network import normal
from .heuristics import (
    body_candidate,
    catalogue_candidates,
    content_region,
    directory_link,
    metadata,
    next_page,
    numbered_catalogue_pager,
    page_type,
    plain_text,
    same_book,
    selector_for,
    visible_anchors,
)


class Generic(Adapter):
    name = "自动识别"
    hosts = ()

    def __init__(self):
        self.body_hint = None
        self.score = None
        self.custom = {}
        self.store = None
        self.catalogue_hint = None
        self.assistant = None
        self.suggestions = {}

    def suggest(self, field, soup):
        hint = getattr(self, field + "_hint")
        if hint:
            node = soup.select_one(hint)
            if node and content_region(node):
                return node
        if not self.assistant:
            return None
        if field not in self.suggestions:
            candidates = {}
            for node in soup.select("[id], [class]"):
                if node.name == "input" or not content_region(node):
                    continue
                selector = selector_for(node)
                if len(selector) > 100:
                    continue
                candidates[selector] = (len(node.select("a[href]")), len(node.get_text(strip=True)))
                if len(candidates) >= 80:
                    break
            choice = self.assistant(field, candidates)
            self.suggestions[field] = choice if isinstance(choice, str) and choice in candidates else None
        selector = self.suggestions[field]
        return soup.select_one(selector) if selector else None

    def load_hints(self, store, url):
        self.store = store
        self.origin = "{0}://{1}".format(*urlsplit(url)[:2])
        row = store.one("SELECT * FROM parser_hints WHERE origin=?", self.origin)
        if row:
            self.body_hint, self.catalogue_hint = row["body"], row["catalogue"]

    def remember(self, field, node):
        selector = selector_for(node)
        if not node.get("class") and not node.get("id"):
            selector = None
        if getattr(self, field + "_hint") == selector:
            return
        setattr(self, field + "_hint", selector)
        if self.store:
            self.store.execute("""INSERT INTO parser_hints VALUES(?,?,?) ON CONFLICT(origin)
                               DO UPDATE SET catalogue=excluded.catalogue,body=excluded.body""",
                               self.origin, self.catalogue_hint, self.body_hint)

    @staticmethod
    def order(chapters):
        numbers = [re.match(r"^(?:第|Chapter\s+)?(\d+)(?:章|回|节|[.、\s]|$)", ch["title"], re.I)
                   for ch in chapters]
        if len(numbers) >= 3 and all(numbers):
            nums = [int(match[1]) for match in numbers]
            if all(a > b for a, b in zip(nums, nums[1:])):
                chapters.reverse()
                for i, ch in enumerate(chapters):
                    ch["index"] = i
                nums.reverse()
            if (nums[0] == 1 and all(a < b for a, b in zip(nums, nums[1:]))
                    and nums[-1] > len(nums)
                    and all(re.match(r"^(?:第\d+[章回节]|Chapter\s+\d+\b)", ch["title"], re.I)
                            for ch in chapters)):
                missing = next(a + 1 for a, b in zip(nums, nums[1:]) if b > a + 1)
                logging.getLogger("novel").warning("目录编号不连续，请核对第 %s 章", missing)

    def catalogue(self, url, soup):
        kind = page_type(soup, url)
        if self.custom.get("back"):
            link = soup.select_one(self.back)
            if link and link.get("href"):
                address = normal(link["href"], url)
                if same_book(url, address):
                    return address
        template = self.custom.get("catalogue")
        key = re.match(r"^/[^/]+/(\d+)(?:/|$)", urlsplit(url).path)
        if template and key:
            address = normal(template.replace("{id}", key[1]), url)
            if same_book(url, address):
                return address
        linked_directory = directory_link(soup, url)
        if linked_directory:
            return linked_directory
        pager = numbered_catalogue_pager(soup, url)
        if pager and pager[0] > 1:
            read_url = value(soup, 'meta[property="og:novel:read_url"]')
            if read_url:
                address = normal(read_url, url)
                folder = urlsplit(url).path.rpartition("/")[0] + "/"
                if same_book(url, address) and urlsplit(address).path == folder and address != url:
                    return address
        if self.custom.get("links") and soup.select_one(self.links):
            return url
        if kind == "chapter" and not soup.select_one('.chapter-list, #chapters, [itemprop="hasPart"]'):
            raise ValueError("识别到章节页，未找到返回目录的链接")
        choices = catalogue_candidates(soup, url, self.catalogue_hint)
        if choices and choices[0][0] >= 2:
            return url
        if self.suggest("catalogue", soup):
            return url
        raise ValueError("无法可靠识别目录，请提供目录页或添加可验证的解析规则")

    def parse_book(self, url, soup):
        book = metadata(soup, url)
        for field in ("title", "author", "summary", "cover"):
            if self.custom.get(field):
                content = value(soup, self.custom[field], "src" if field == "cover" else "content")
                if content:
                    book[field] = normal(content, url) if field == "cover" else content
        return book

    def chapter_links(self, url, soup):
        if self.custom.get("links"):
            matches = [item for item in super().chapter_links(url, soup)
                       if same_book(url, item[1]) and content_region(item[0])]
            if matches:
                yield from matches
                return
        choices = catalogue_candidates(soup, url, self.catalogue_hint)
        if choices and choices[0][0] >= 2:
            score, node, anchors = choices[0]
            self.score = round(score, 1)
        else:
            node = self.suggest("catalogue", soup)
            if not node:
                return
            anchors = visible_anchors(node, url)
            if len({a[1] for a in anchors}) < 2:
                return
        self.remember("catalogue", node)
        # Exclude links into other books and inner pages when a stable book key is present.
        key = re.search(r"/(\d+)/?$", urlsplit(url).path)
        if key:
            family = [a for a in anchors if f"/{key[1]}/" in urlsplit(a[1]).path]
            if family:
                anchors = family
        addresses = {address for _, address, _ in anchors}
        for node, address, title in anchors:
            base = re.sub(r"_\d+(?=\.\w+$)", "", address)
            if base != address and base in addresses:
                continue
            yield node, address, title

    def parse_chapter(self, soup):
        body = soup.select_one(self.content) if self.custom.get("content") else None
        if (not body or not content_region(body) or len(body.get_text(strip=True)) < 2
                or sum(len(a.get_text(strip=True)) for a in body.select("a")) > len(body.get_text(strip=True)) / 2):
            body = body_candidate(soup, self.body_hint)
        if not body:
            body = self.suggest("body", soup)
            if body and (body.find("a") or not content_region(body)):
                raise ValueError("辅助规则未通过正文校验")
        if not body:
            raise ValueError("未找到正文")
        title = value(soup, "h1")
        text = plain_text(body)
        if title:
            text = re.sub(r"^" + re.escape(title) + r"\s*(?:\(\d+/\d+\))?\s*\n", "", text)
        # A final page can contain a single punctuation mark. Cleaner validates the whole chapter.
        if not text or any(marker in text for marker in (
            "登录后阅读", "请先登录", "请输入验证码", "购买本章", "本章为VIP", "订阅后阅读"
        )):
            raise ValueError("正文为空或受限")
        self.remember("body", body)
        return text

    def next_page(self, url, soup, kind):
        field = "next_list" if kind == "catalogue" else "next_body"
        if self.custom.get(field):
            node = soup.select_one(self.custom[field])
            if node and not re.search("下一章|next chapter", node.get_text(), re.I):
                address = link_url(node, url)
                if address and same_book(url, address):
                    return address
        href = next_page(soup, url, kind)
        if kind == "chapter":
            # A series number may be part of the title itself, e.g. "Story (1/7)(3/3)".
            heading = value(soup, "h1")
            prefix = soup.get_text(" ", strip=True)[:500]
            if heading:
                prefix = prefix.replace(heading, "")
            marker = re.search(r"[(（](\d+)\s*/\s*(\d+)[)）]", prefix[:180])
            if marker and int(marker[1]) < int(marker[2]) and not href:
                raise ValueError("未找到章内下一页，无法下载完整正文")
        return href

    def catalogue_end(self, url, soup):
        href = value(soup, 'meta[property="og:novel:latest_chapter_url"]')
        if href and same_book(url, normal(href, url)):
            return normal(href, url)

    def following_chapter(self, url, soup):
        for link in soup.select("a[href]"):
            if re.search("下一章|下一回|next chapter", link.get_text(strip=True), re.I):
                address = link_url(link, url)
                if address and same_book(url, address) and address != url:
                    return address

    def get_latest_chapter(self, chapters):
        return chapters[-1]["title"] if chapters else ""
