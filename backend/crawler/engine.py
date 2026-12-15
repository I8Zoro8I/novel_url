import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..storage import digest
from .challenge import HumanVerification, VerificationInterrupted
from .network import Network, normal
from .registry import choose
from .verification import verify

log = logging.getLogger("novel")
VERIFY_WINDOW = ("verification_opening", "verifying")
VERIFY_STATES = ("verification_required", "verification_queued", *VERIFY_WINDOW)
ACTIVE = ("queued", "running", "paused", *VERIFY_STATES)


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
    end = site.catalogue_end(catalog, page)
    if end:
        book["catalogue_end"] = end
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
    def __init__(self, store, network=Network, verifier=verify):
        self.s = store
        self.network = network
        self.verifier = verifier
        self.confirmations = {}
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
            row = db.execute("SELECT state FROM jobs WHERE id=?", (job,)).fetchone()
            if action == "verified":
                if not row or row["state"] != "verifying" or job not in self.confirmations:
                    raise ValueError("验证窗口尚未打开或已关闭")
                self.confirmations[job].set()
                return
            state, allowed = {
                "pause": ("paused", ("running", "queued")),
                "resume": ("queued", ("paused", "failed")),
                "cancel": ("cancelled", ACTIVE),
                "verify": ("verification_queued", ("verification_required",)),
                "defer_verification": ("verification_required", ("verification_queued", *VERIFY_WINDOW)),
            }[action]
            if not row or row["state"] not in allowed:
                raise ValueError("任务状态已变化")
            db.execute("""UPDATE jobs SET state=?,speed=0,
                       verification_url=CASE WHEN ?='cancelled' THEN NULL ELSE verification_url END
                       WHERE id=?""", (state, state, job))
            db.commit()
            if state in ("queued", "verification_queued"):
                self.pool.submit(self.run, job, state == "verification_queued")

    def check(self, job, states=("running",)):
        if self.closing or self.s.one("SELECT state FROM jobs WHERE id=?", job)["state"] not in states:
            raise Stopped()

    def verify_job(self, job, net):
        confirmation = threading.Event()
        with self.lock:
            self.confirmations[job] = confirmation
        try:
            def opened():
                with self.s.db() as db:
                    if not db.execute("""UPDATE jobs SET state='verifying',error=''
                                       WHERE id=? AND state='verification_opening'""", (job,)).rowcount:
                        raise Stopped()

            url = self.s.one("SELECT verification_url FROM jobs WHERE id=?", job)["verification_url"]
            if not url:
                raise Stopped()
            cookies = self.verifier(net, url, opened, confirmation.is_set, lambda: self.check(job, VERIFY_WINDOW))
            self.check(job, VERIFY_WINDOW)
            net.use_verification(url, cookies)
            with self.s.db() as db:
                if not db.execute("""UPDATE jobs SET state='running',error='',failed=0,done=0,
                                   verification_url=NULL WHERE id=? AND state='verifying'""", (job,)).rowcount:
                    raise Stopped()
        finally:
            with self.lock:
                self.confirmations.pop(job, None)

    def run(self, job, manual=False):
        with self.s.db() as db:
            if manual:
                claimed = db.execute("""UPDATE jobs SET state='verification_opening'
                                     WHERE id=? AND state='verification_queued'""", (job,))
            else:
                claimed = db.execute("""UPDATE jobs SET state='running',error='',failed=0,done=0,speed=0
                                     WHERE id=? AND state='queued'""", (job,))
            if not claimed.rowcount:
                return
        net = None
        try:
            net = self.network()
            if manual:
                self.verify_job(job, net)
            self.download(job, net)
        except HumanVerification as exc:
            self.s.execute("""UPDATE jobs SET state='verification_required',verification_url=?,error=?,speed=0
                           WHERE id=? AND state='running'""", normal(exc.url), str(exc), job)
        except VerificationInterrupted as exc:
            self.s.execute("""UPDATE jobs SET state='verification_required',error=?,speed=0
                           WHERE id=? AND state IN ('verification_opening','verifying')""", str(exc), job)
        except Stopped:
            self.s.execute("UPDATE jobs SET state='queued' WHERE id=? AND state='running'", job)
            self.s.execute("""UPDATE jobs SET state='verification_required',error='验证窗口已关闭，请重新打开。'
                           WHERE id=? AND state IN ('verification_opening','verifying')""", job)
        except Exception as exc:
            log.exception("任务 %s 失败", job)
            self.s.execute("""UPDATE jobs SET state='failed',error=?,speed=0,verification_url=NULL
                           WHERE id=? AND state IN ('running','verification_opening','verifying')""",
                           str(exc)[:800], job)
        finally:
            if net:
                net.close()

    def download(self, job, net):
        row = self.s.one("SELECT * FROM jobs WHERE id=?", job)
        check = lambda: self.check(job)
        site, book, chapters = discover(net, row["url"], check)
        end = book.pop("catalogue_end", None)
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
        chapter_urls = {ch["url"] for ch in chapters} if end else None
        for pos, ch in enumerate(chapters):
            check()
            extend = end and pos == len(chapters) - 1 and ch["url"] != end
            item = index.get(ch["id"]) or index.get(ch["url"])
            if item and (not row["fresh"] or item["task"] == job):
                try:
                    self.s.read(item["sha"])
                    ch["sha"] = item["sha"]
                except (OSError, ValueError):
                    pass
            if "sha" not in ch or extend or not ch["title"]:
                try:
                    first = site.page(net, ch["url"])
                    ch["title"] = ch["title"] or site.chapter_title(first[1])
                    text = []
                    for address, part in pages(site, net, first, site.next_body, check, 80):
                        if "sha" not in ch:
                            text.append(site.parse_chapter(part))
                    if extend:
                        following = site.following_chapter(address, part)
                        if not following or following in chapter_urls or len(chapters) >= 10000:
                            raise ValueError("在到达站点末章前无法继续目录，已保留旧版")
                    if "sha" not in ch:
                        body = "\n".join(text)
                        ch["sha"] = self.s.stage(bid, ch, body, job)
                        size += len(body.encode())
                    if extend:
                        # Some directories only expose the first page in HTML.
                        chapter_urls.add(following)
                        chapters.append(dict(id=digest(following)[:24], url=following, title=""))
                        self.s.execute("UPDATE jobs SET total=? WHERE id=?", len(chapters), job)
                except (Stopped, HumanVerification):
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
