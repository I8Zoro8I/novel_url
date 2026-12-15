import json
import re
import soupsieve

from .base import Adapter
from .sites.guwendao import Guwen
from .sites.mopbook import Mopbook
from .sites.qidiy import Qidiy
from .sites.standard_ebooks import StandardEbooks

BUILTIN = [Guwen(), Qidiy(), StandardEbooks(), Mopbook(), Adapter()]
SITES = BUILTIN[:]
FIELDS = ("title", "author", "summary", "cover", "links", "content", "back", "next_list", "next_body")


def configure(rules):
    custom = []
    for rule in rules:
        site = Adapter()
        host = rule.get("host", "").strip().lower()
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host):
            raise ValueError("请输入正确域名，无需协议与路径")
        if any(host in s.hosts for s in custom):
            raise ValueError("存在重复域名")
        site.hosts = (host,)
        site.name = "自定义 · " + host
        for key in FIELDS:
            if rule.get(key):
                try:
                    soupsieve.compile(rule[key])
                except Exception as exc:
                    raise ValueError("CSS 选择器无效：" + key) from exc
                setattr(site, key, rule[key])
        custom.append(site)
    SITES[:] = custom + BUILTIN


def rules_for(store):
    item = store.one("SELECT value FROM config WHERE key='rules'")
    return json.loads(item["value"]) if item else []


def choose(url):
    return next(s for s in SITES if s.identify(url))
