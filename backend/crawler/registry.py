import json
import re
from copy import copy
from pathlib import Path
from urllib.parse import urlsplit

import soupsieve

from .generic import Generic
from .sites.guwendao import Guwen
from .sites.mopbook import Mopbook
from .sites.qidiy import Qidiy
from .sites.standard_ebooks import StandardEbooks

FALLBACK = Generic()
HINTS = {entry["host"]: entry for entry in
         json.loads(Path(__file__).with_name("rules.json").read_text("utf8"))}
BUILTIN = [Guwen(), Qidiy(), StandardEbooks(), Mopbook(), FALLBACK]
SITES = BUILTIN[:]
FIELDS = ("title", "author", "summary", "cover", "links", "content", "back", "next_list", "next_body")


def configured_site(rule):
    site = Generic()
    host = rule.get("host", "").strip().lower()
    if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host):
        raise ValueError("请输入正确域名，无需协议与路径")
    site.hosts = (host,)
    site.name = "自定义 · " + host
    site.custom = HINTS.get(host, {}) | rule
    template = rule.get("catalogue")
    if template and not re.fullmatch(r"/[\w/-]*\{id\}[\w/.-]*", template):
        raise ValueError("目录模板需为含 {id} 的站内路径")
    for key in FIELDS:
        if site.custom.get(key):
            try:
                soupsieve.compile(site.custom[key])
            except Exception as exc:
                raise ValueError("CSS 选择器无效：" + key) from exc
            setattr(site, key, site.custom[key])
    return site


def configure(rules):
    custom = [configured_site(rule) for rule in rules]
    if len({site.hosts for site in custom}) != len(custom):
        raise ValueError("存在重复域名")
    SITES[:] = custom + BUILTIN


def rules_for(store):
    item = store.one("SELECT value FROM config WHERE key='rules'")
    return json.loads(item["value"]) if item else []


def choose(url, store=None, assistant=None):
    for site in SITES:
        if site is not FALLBACK and site.identify(url):
            result = copy(site)
            break
    else:
        hint = HINTS.get(urlsplit(url).hostname)
        result = configured_site(hint) if hint else Generic()
    if isinstance(result, Generic):
        result.suggestions = {}
        result.assistant = assistant
    if store and isinstance(result, Generic):
        result.load_hints(store, url)
    return result


def catalogue(site, url, page):
    if isinstance(site, Generic):
        return site.catalogue(url, page)
    try:
        return site.catalogue(url, page)
    except ValueError:
        return Generic().catalogue(url, page)


def chapter_list(site, url, page):
    chapters = list(site.parse_chapter_list(url, page))
    if not chapters and not isinstance(site, Generic):
        chapters = list(Generic().parse_chapter_list(url, page))
    if not chapters:
        raise ValueError("目录页解析为空，已保留旧版")
    return chapters


def chapter_text(site, page):
    if not isinstance(site, Generic) and not page.select_one(site.content):
        return Generic().parse_chapter(page)
    return site.parse_chapter(page)
