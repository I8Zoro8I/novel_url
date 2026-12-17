import json
import math
import re
from collections import Counter
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag
from soupsieve import escape

from .network import normal


CHAPTER_LABEL = re.compile(
    r"(?:第.{1,32}(?:章|回|节|節|卷|篇)|序章|楔子|前言|后记|後記|番外|尾声|"
    r"終章|终章|正文|Chapter\s+[\w.-]+|Prologue|Epilogue|^\d+(?:[.、\s]|$))",
    re.I,
)
PAGINATION_LABEL = re.compile(
    r"^(?:首页|上一页|上页|下页|下一页|末页|首页|上一章|下一章|"
    r"目录|目录页|返回|更多|展开|收起|first|previous|next|last|more|…+|\.{2,})$",
    re.I,
)
DIRECTORY_LABEL = re.compile(r"(?:目录|目錄|(?:全部|完整|查看|更多)(?:章节|章節)|chapterlist|tableofcontents|^toc$)", re.I)
CHAPTER_TITLE = re.compile(
    r"^(?:(?:第.{1,40}(?:章|回|节|節|卷|篇))|(?:序章|楔子|尾声|終章|终章|"
    r"Chapter\s+[\w.-]+|Prologue|Epilogue))",
    re.I,
)
NOISE = re.compile(
    r"(?:广告|廣告|推广|推廣|下载|下載|收藏|举报|舉報|手机阅读|手機閱讀|"
    r"加入书架|加入書架|返回目录|返回目錄|上一章|下一章|章节目录|章節目錄|"
    r"请记住|請記住|最新网址|最新網址|小说推荐|小說推薦|"
    r"广告位|advertisement|sponsored|share|social|comment|recommend)",
    re.I,
)
SKIP_TAGS = "script,style,noscript,iframe,svg,canvas,form,button,nav,footer,header,aside"
INCOMPLETE = re.compile(r"当前浏览器转码失败|请退出[“「\"]?阅读模式[”」\"]?显示完整内容")


def _meta(soup, selectors):
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            result = (node.get("content") or node.get_text(" ", strip=True) or "").strip()
            if result:
                return result
    return ""


def _jsonld(soup):
    def walk(value):
        if isinstance(value, list):
            for item in value:
                yield from walk(item)
        elif isinstance(value, dict):
            yield value
            for key in ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement"):
                if key in value:
                    yield from walk(value[key])

    for script in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(script.string or script.get_text())
        except (TypeError, ValueError):
            continue
        for item in walk(payload):
            yield item


def _text(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("name") or value.get("url") or value.get("contentUrl")
                   or value.get("@id") or "").strip()
    if isinstance(value, list):
        return next((text for item in value if (text := _text(item))), "")
    return ""


def metadata(soup, url):
    structured = list(_jsonld(soup))
    book = next((item for item in structured
                 if any(word in str(item.get("@type", "")).lower()
                        for word in ("book", "creativework", "article"))), {})
    title = (
        _meta(soup, ('meta[property="og:novel:book_name"]', 'meta[property="og:book:name"]',
                     'meta[property="og:title"]', 'meta[name="twitter:title"]'))
        or _text(book.get("name") or book.get("headline"))
        or _meta(soup, ('meta[name="title"]',))
        or _meta(soup, ("h1",))
    )
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)
    author = (
        _meta(soup, ('meta[property="og:novel:author"]', 'meta[name="author"]',
                     'meta[property="book:author"]'))
        or _text(book.get("author") or book.get("creator"))
        or _meta(soup, (".author, #author, [itemprop=author]",))
    )
    summary = (
        _meta(soup, ('meta[property="og:description"]', 'meta[name="description"]',
                     'meta[name="twitter:description"]'))
        or _text(book.get("description"))
        or _meta(soup, ("#intro, .intro, .summary, [itemprop=description]",))
    )
    cover = (
        _meta(soup, ('meta[property="og:image"]', 'meta[name="twitter:image"]'))
        or _text(book.get("image"))
    )
    if not cover:
        image = soup.select_one('[itemprop="image"], #fmimg img, .cover img')
        cover = (image.get("content") or image.get("src") or image.get("data-src") or "") if image else ""
    if title and soup.select_one("h1") and CHAPTER_TITLE.match(title):
        title = _meta(soup, ('meta[property="og:novel:book_name"]',)) or _text(book.get("name"))
    return {
        "title": title[:300],
        "author": re.sub(r"^作\s*者[：:\s]+", "", author)[:200],
        "summary": summary[:3000],
        "cover": _absolute(cover, url),
        "site": urlsplit(url).hostname or "",
    }


def _absolute(href, base):
    if not href:
        return ""
    try:
        return normal(href, base)
    except ValueError:
        return ""


def same_book(base, address):
    source, target = urlsplit(base), urlsplit(address)
    if source[:2] != target[:2]:
        return False
    pattern = r"/(?:book|info|novel|read|books)/(\d+)(?:/|$)"
    a, b = re.search(pattern, source.path), re.search(pattern, target.path)
    return not (a and b and a[1] != b[1])


def selector_for(node):
    if node.get("id"):
        return "#" + escape(node["id"])
    if node.get("class"):
        return node.name + "." + escape(node["class"][0])
    return node.name


def content_region(node):
    return (node.name not in ("nav", "aside", "header", "footer", "form", "script", "style")
            and not node.find_parent(["nav", "aside", "header", "footer", "form"])
            and not node.has_attr("hidden") and not node.find_parent(attrs={"hidden": True})
            and not NOISE.search(" ".join([node.get("id", ""), *node.get("class", [])])))


def page_type(soup, url):
    if dynamic_shell(soup):
        return "dynamic"
    if CHAPTER_TITLE.match(_meta(soup, ("h1",))) or soup.select_one('[itemprop="articleBody"]'):
        return "chapter"
    if directory_link(soup, url) or soup.select_one('meta[property="og:novel:book_name"]'):
        return "detail"
    return "catalogue"


def visible_anchors(node, base):
    result = []
    for anchor in node.select("a[href]"):
        title = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
        address = _absolute(anchor.get("href", ""), base)
        if not title or not address or address == base or len(title) > 100:
            continue
        if PAGINATION_LABEL.fullmatch(title.strip(" >»›«<")) or DIRECTORY_LABEL.search(title) or anchor.has_attr("hidden"):
            continue
        if not same_book(base, address):
            continue
        if anchor.find_parent(["aside", "footer", "header"]) or anchor.find_parent(attrs={"hidden": True}):
            continue
        if any(re.search(r"latest|recent|recommend|related|ranking|suggest|^ads?$", part, re.I)
               for parent in anchor.parents for part in (parent.get("id", ""), *parent.get("class", []))):
            continue
        result.append((anchor, address, title))
    return result


def _candidate_nodes(soup):
    nodes = {}
    for anchor in soup.select("a[href]"):
        parent = anchor.parent
        depth = 0
        while isinstance(parent, Tag) and parent.name not in ("html", "body") and depth < 7:
            if parent.name in ("ul", "ol", "dl", "table", "tbody", "section", "div", "main", "article"):
                nodes[id(parent)] = parent
            parent = parent.parent
            depth += 1
    return nodes.values()


def catalogue_candidates(soup, url, hint=None):
    ranked = []
    for node in _candidate_nodes(soup):
        anchors = visible_anchors(node, url)
        if not anchors:
            continue
        titles = [title for _, _, title in anchors]
        linked = sum(bool(CHAPTER_LABEL.search(title)) for title in titles)
        paths = [urlsplit(address).path for _, address, _ in anchors]
        repeated_paths = max(Counter(p.rpartition("/")[0] for p in paths).values())
        label = " ".join([node.get("id", ""), *node.get("class", [])])
        if NOISE.search(label) or re.search("latest|recent|最新章节", label, re.I):
            continue
        familiar = re.search(r"chapter|toc|catalog|list|目录", label, re.I)
        if not linked and (not familiar or len(anchors) < 2) and (
                len(anchors) < 3 or repeated_paths < 3 or not any(re.search(r"\d", path) for path in paths)):
            continue
        text_length = len(node.get_text(" ", strip=True))
        outside_links = max(0, len(node.select("a[href]")) - len(anchors))
        score = (
            min(linked, 12) * 2.2
            + min(len(anchors), 12) * 0.7
            + (2 if node.name in ("ul", "ol", "dl") else 0)
            + (5 if familiar else 0)
            + linked / len(anchors) * 5
            + (1.5 if repeated_paths >= 2 else 0)
            - min(outside_links, 12) * 1.3
            - min(max(0, text_length - sum(map(len, titles))), 5000) / 500
        )
        if len(anchors) >= 3:
            score += 2
        if hint and selector_for(node) == hint:
            score += 1
        score += math.log2(len(anchors))
        ranked.append((score, node, anchors))
    ranked.sort(key=lambda item: (item[0], len(item[2])), reverse=True)
    return ranked


def directory_link(soup, url):
    ranked = []
    for anchor in soup.select("a[href]"):
        title = re.sub(r"\s+", "", anchor.get_text(" ", strip=True))
        address = _absolute(anchor.get("href", ""), url)
        if not address or address == url or not same_book(url, address):
            continue
        score = 8 if "index" in anchor.get("rel", []) else 0
        if DIRECTORY_LABEL.search(title):
            score += 5
        if score and re.search(r"(?:全部|完整|全本)", title):
            score += 3
        if score:
            ranked.append((score, address))
    return max(ranked, default=(0, ""))[1]


def _trim_noise(node):
    for tag in list(node.select(SKIP_TAGS)):
        tag.decompose()
    for tag in list(node.select("[hidden], [aria-hidden=true], .ads, .ad, .advert, .advertisement")):
        tag.decompose()
    for tag in reversed(node.select("div,section,center,p,span,a")):
        label = " ".join((tag.get("id", ""), " ".join(tag.get("class", [])),
                          tag.get("role", "")))
        text = tag.get_text(" ", strip=True)
        if (NOISE.search(label) and not tag.find("p") and len(text) < 200) or (len(text) < 100 and (
                (tag.name == "a" and NOISE.search(text)) or
                re.fullmatch(r"[（(]?本章还?未完[，, ]*请点击下(?:一)?页继续阅读[）)]?|广告|推广|手机阅读|加入书架", text))):
            tag.decompose()
    return node


def body_candidate(soup, hint=None):
    ranked = []
    for node in soup.select("article, main, section, div, [itemprop=text], [role=main], [itemprop=articleBody]"):
        if not content_region(node):
            continue
        text = node.get_text(" ", strip=True)
        length = len(text)
        if length < 2:
            continue
        link_text = sum(len(a.get_text(" ", strip=True)) for a in node.select("a"))
        if link_text > length * .5:
            continue
        paragraphs = len(node.find_all("p", recursive=False))
        semantic = 5 if node.name in ("article", "main") or node.get("itemprop") == "text" else 0
        known = 8 if node.get("id") in ("content", "chaptercontent", "chapter-content", "txt") else 0
        if not (known or semantic or paragraphs or node.find("br") or length >= 40 or node.get("class")):
            continue
        score = math.log1p(length) * 5 + min(paragraphs, 30) * 0.7 + semantic + known
        score -= (link_text / max(length, 1)) * 30
        score -= min(10, len(node.select("nav,header,footer,aside,a,form")))
        if hint and selector_for(node) == hint:
            score += 2
        ranked.append((score, length, node))
    if not ranked:
        return None
    return max(ranked, key=lambda item: (item[0], item[1]))[2]


def plain_text(node):
    clone = BeautifulSoup(str(node), "html.parser")
    content = clone.find()
    if not content:
        return ""
    _trim_noise(content)
    for br in content.select("br"):
        br.replace_with("\n")
    for para in content.select("p, div, li"):
        para.insert_before("\n")
    return "\n".join(line.strip() for line in content.get_text().splitlines() if line.strip())


def numbered_catalogue_pager(soup, url):
    folder = urlsplit(url).path.rpartition("/")[0]
    for pager in soup.select(".pagination"):
        current = pager.select_one('[aria-current="page"], .active')
        label = current.get_text(strip=True) if current else ""
        if not re.fullmatch(r"[1-9][0-9]{0,5}", label):
            continue
        number = int(label)
        for anchor in pager.select("a[href]"):
            if anchor.get_text(strip=True) != str(number + 1):
                continue
            address = _absolute(anchor["href"], url)
            if (address and address != url and same_book(url, address)
                    and urlsplit(address).path.rpartition("/")[0] == folder):
                return number, address
        return number, ""
    return None


def next_page(soup, url, kind):
    if kind == "catalogue":
        pager = numbered_catalogue_pager(soup, url)
        if pager and pager[1]:
            return pager[1]
    ranked = []
    current_path = urlsplit(url).path.rsplit("/", 1)[-1]
    current_stem = re.sub(r"\.[^.]+$", "", current_path)
    current_base = re.sub(r"_\d+$", "", current_stem)
    for anchor in soup.select("a[href]"):
        title = re.sub(r"\s+", "", anchor.get_text(" ", strip=True))
        address = _absolute(anchor.get("href", ""), url)
        if not address or address == url or not same_book(url, address):
            continue
        address_path = urlsplit(address).path.rsplit("/", 1)[-1]
        address_stem = re.sub(r"\.[^.]+$", "", address_path)
        same_chapter = re.sub(r"_\d+$", "", address_stem) == current_base
        if kind == "chapter" and same_chapter and re.search(r"(?:下一章|next\s*chapter)", title, re.I):
            ranked.append((9, address))
            continue
        rel = " ".join(anchor.get("rel", []))
        score = 4 if "next" in rel.lower().split() else 0
        if re.search(r"(?:下一页|下页|下一部分|next\s*page)", title, re.I) or "next-part" in anchor.get("class", []):
            score += 4
        if re.search(r"(?:上一页|上页|上一章|下一章|目录|返回|previous|next\s*chapter)", title, re.I):
            score -= 6
        if kind == "chapter" and not re.search("下一页|下页|下一部分|nextpage", title, re.I) and "next-part" not in anchor.get("class", []):
            score = 0
        if kind == "catalogue" and re.search(r"(?:下一章|next\s*chapter)", title, re.I):
            score -= 8
        if kind == "chapter" and re.search(r"(?:目录|返回|回到)", title, re.I):
            score -= 8
        if score > 0:
            ranked.append((score, address))
    return max(ranked, default=(0, ""))[1]


def dynamic_shell(soup):
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    if len(text) > 500:
        return False
    scripts = soup.select("script[src]")
    app_root = soup.select_one("#app, #root, #__next, [data-reactroot], [ng-app]")
    return bool((app_root and (scripts or soup.select_one("script"))) or
                (scripts and soup.select_one('[aria-busy=true], .loading, [data-ajax]')))
