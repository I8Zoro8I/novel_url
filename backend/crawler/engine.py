import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..storage import digest
from .network import Network, normal
from .registry import choose

log = logging.getLogger("novel")
ACTIVE = ("queued", "running", "paused")


class Stopped(Exception):
    pass


def pages(site, net, first, selector, check, limit):
    seen = set()
    url, soup = first
    while True:
        check()
        if url in seen or len(seen) >= limit:
            raise ValueError("分页循环或超出上限")
        seen.add(url)
        link = soup.select_one(selector)
        href = link.get("href") if link else ""
        yield url, soup
        if not href:
            return
        url, soup = site.page(net, normal(href, url))


def discover(net, url, check=lambda: None):
    site = choose(url)
    start, page = site.page(net, url)
    site = choose(start)
    catalog = site.catalogue(start, page)
    if catalog != start:
        check()
        catalog, page = site.page(net, catalog)
        site = choose(catalog)
    book = site.parse_book(catalog, page)
    book.update(id=digest(catalog)[:24], original=url, url=catalog, alias="")
    items = {}
    urls = set()
    for current, soup in pages(site, net, (catalog, page), site.next_list, check, 500):
        chapter_list = list(site.parse_chapter_list(current, soup))
        if not chapter_list:
            raise ValueError("目录页解析为空，已保留旧版")
        for ch in chapter_list:
            if ch["url"] not in urls:
                ch["id"] = digest(ch["id"])[:24]
                items.setdefault(ch["id"], ch)
                urls.add(ch["url"])
    chapters = list(items.values())
    book["latest"] = site.get_latest_chapter(chapters)
    return site, book, chapters


class Engine:
    # One worker owns all writes to the content store, including URL aliases.
    def __init__(self, store, network=Network):
        self.s = store
        self.network = network
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(1)
        self.closing = False

    def start(self):
        for row in self.s.rows("SELECT id FROM jobs WHERE state='queued' ORDER BY id"):
            self.pool.submit(self.run, row["id"])

    def close(self):
        self.closing = True
        self.pool.shutdown(wait=True, cancel_futures=True)

    def submit(self, url, fresh=False):
        url = normal(url)
        with self.lock:
            prev = self.s.one("SELECT * FROM jobs WHERE url=? ORDER BY id DESC LIMIT 1", url)
            if prev and prev["state"] in ACTIVE:
                return prev["id"]
            book = self.s.one("SELECT * FROM books WHERE url=? OR original=?", url, url)
            job = self.s.execute("INSERT INTO jobs(url,book,title,state,fresh) VALUES(?,?,?,'queued',?)",
                                 url, book["id"] if book else None,
                                 book["title"] if book else url, fresh)
            self.pool.submit(self.run, job)
            return job

    def control(self, job, action):
        with self.lock, self.s.db() as db:
            state, allowed = {
                "pause": ("paused", ("running", "queued")),
                "resume": ("queued", ("paused", "failed")),
                "cancel": ("cancelled", ACTIVE)
            }[action]
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if not row or row["state"] not in allowed:
                raise ValueError("任务状态已变化")
            db.execute("UPDATE jobs SET state=?,speed=0 WHERE id=?", (state, job))
            db.commit()
            if state == "queued":
                self.pool.submit(self.run, job)

    def check(self, job):
        if self.closing or self.s.one("SELECT state FROM jobs WHERE id=?", job)["state"] != "running":
            raise Stopped()

    def run(self, job):
        with self.s.db() as db:
            if not db.execute("""UPDATE jobs SET state='running',error='',failed=0,done=0,speed=0
                               WHERE id=? AND state='queued'""", (job,)).rowcount:
                return
        net = None
        try:
            net = self.network()
            self.download(job, net)
        except Stopped:
            self.s.execute("UPDATE jobs SET state='queued' WHERE id=? AND state='running'", job)
        except Exception as exc:
            log.exception("任务 %s 失败", job)
            self.s.execute("UPDATE jobs SET state='failed',error=?,speed=0 WHERE id=? AND state='running'",
                           str(exc)[:800], job)
        finally:
            if net:
                net.close()

    def download(self, job, net):
        row = self.s.one("SELECT * FROM jobs WHERE id=?", job)
        check = lambda: self.check(job)
        site, book, chapters = discover(net, row["url"], check)
        bid = book["id"]
        self.s.execute("UPDATE jobs SET book=?,title=?,total=? WHERE id=?",
                       bid, book["title"], len(chapters), job)
        old = self.s.one("SELECT * FROM books WHERE id=?", bid)
        if old:
            book["alias"] = old["alias"]
        saved = self.s.rows("SELECT *,0 AS task FROM chapters WHERE book=?", bid)
        saved += self.s.rows("SELECT * FROM cache WHERE book=?", bid)
        index = {key: r for r in saved for key in (r["id"], r["url"])}
        start = time.monotonic()
        count = size = 0
        errors = []
        seen = set()
        ready = []
        duplicates = []
        for ch in chapters:
            check()
            item = index.get(ch["id"]) or index.get(ch["url"])
            if item and (not row["fresh"] or item["task"] == job):
                try:
                    self.s.read(item["sha"])
                    ch["sha"] = item["sha"]
                except (OSError, ValueError):
                    pass
            if "sha" not in ch:
                try:
                    first = site.page(net, ch["url"])
                    text = "\n".join(site.parse_chapter(p) for _, p in
                                     pages(site, net, first, site.next_body, check, 80))
                    ch["sha"] = self.s.stage(bid, ch, text, job)
                    size += len(text.encode())
                except Stopped:
                    raise
                except Exception as exc:
                    errors.append(f'{ch["title"]}：{exc}')
                    self.s.execute("UPDATE jobs SET failed=?,error=? WHERE id=?",
                                   len(errors), "\n".join(errors)[:800], job)
                    if len(errors) >= 3 or getattr(getattr(exc, "response", None), "status_code", 0) in (401,403,429) or "受限" in str(exc) or "限制" in str(exc):
                        break
                    continue
            count += 1
            if ch["sha"] not in seen:
                ready.append(ch)
                seen.add(ch["sha"])
            else:
                duplicates.append(ch)
            if size or count % 100 == 0 or count == len(chapters):
                self.s.execute("UPDATE jobs SET done=?,speed=? WHERE id=?", count,
                               size / (time.monotonic() - start + .001), job)
        if errors:
            raise ValueError("\n".join(errors))
        check()
        book["latest"] = site.get_latest_chapter(ready)
        self.s.publish(job, book, ready, duplicates)
