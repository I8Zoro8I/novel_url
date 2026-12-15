import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from ..storage import digest
from .challenge import HumanVerification, VerificationInterrupted
from .cleanup import Cleaner
from .heuristics import INCOMPLETE, metadata
from .network import Network, normal
from .registry import catalogue, chapter_list, chapter_text, choose
from .verification import verify

log = logging.getLogger("novel")
VERIFY_WINDOW = ("verification_opening", "verifying")
VERIFY_STATES = ("verification_required", "verification_queued", *VERIFY_WINDOW)
ACTIVE = ("queued", "analyzing", "resuming", "running", "paused", *VERIFY_STATES)


class Stopped(Exception):
    pass


def error_text(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"来源网站返回 HTTP {exc.response.status_code}"
    return re.sub(r"https?://[^\s'\"<>]+", "[网址]", str(exc))[:800]


def pages(site, net, first, selector, check, limit, *, cursor=None, kind=None):
    cursor = cursor if cursor is not None else {}
    seen = set(cursor.get("seen", []))
    url, soup = first
    while True:
        check()
        if url in seen or len(seen) >= limit:
            raise ValueError("分页循环或超出上限")
        seen.add(url)
        if hasattr(site, "next_page"):
            kind = kind or ("catalogue" if selector == site.next_list else "chapter")
            href = site.next_page(url, soup, kind)
        else:
            link = soup.select_one(selector)
            href = link.get("href") if link else ""
        cursor.update(seen=list(seen), next=normal(href, url) if href else None)
        yield url, soup
        if not href:
            return
        check()
        url, soup = site.page(net, cursor["next"])


def identify(net, url, check, store, assistant):
    site = choose(url, store, assistant)
    start, page = site.page(net, url)
    if start != url:
        site = choose(start, store, assistant)
    entry_metadata = metadata(page, start)
    catalog = catalogue(site, start, page)
    if catalog != start:
        check()
        catalog, page = site.page(net, catalog)
        site = choose(catalog, store, assistant)
    catalog_metadata = metadata(page, catalog) if catalog != start else entry_metadata
    try:
        book = site.parse_book(catalog, page)
    except ValueError:
        if not catalog_metadata["title"]:
            raise
        book = catalog_metadata.copy()
    for key in ("title", "author", "summary", "cover", "site"):
        book[key] = book.get(key) or catalog_metadata[key] or entry_metadata[key]
    if start != catalog:
        for key in ("author", "summary", "cover"):
            book[key] = entry_metadata[key] or book[key]
        if book["title"] in ("目录", "章节目录", "全部章节", "Table of Contents"):
            book["title"] = entry_metadata["title"]
    if not book["title"]:
        raise ValueError("未找到书名")
    book.update(id=digest(catalog)[:24], original=url, url=catalog, alias="")
    end = site.catalogue_end(catalog, page)
    if end:
        book["catalogue_end"] = end
    return site, book, (catalog, page)


def discover(net, url, check=lambda: None, progress=None, saved=None, store=None, assistant=None):
    cursor = {}
    chapters = []
    if saved and (saved.get("complete") or saved.get("cursor", {}).get("next")):
        book, chapters = saved["book"], saved["chapters"]
        site = choose(book["url"], store, assistant)
        if saved.get("complete"):
            return site, book, chapters
        cursor = saved["cursor"]
        first = site.page(net, cursor["next"])
    else:
        site, book, first = identify(net, url, check, store, assistant)
    ids = {ch["id"] for ch in chapters}
    urls = {ch["url"] for ch in chapters}
    for current, soup in pages(site, net, first, site.next_list, check, 500,
                               cursor=cursor, kind="catalogue"):
        for ch in chapter_list(site, current, soup):
            if ch["url"] not in urls:
                ch["id"] = digest(ch["id"])[:24]
                if ch["id"] in ids:
                    ch["id"] = digest(ch["url"])[:24]
                ids.add(ch["id"])
                ch["index"] = len(chapters)
                chapters.append(ch)
                urls.add(ch["url"])
        if progress and cursor["next"]:
            progress(book, chapters, False, cursor)
    if hasattr(site, "order"):
        site.order(chapters)
    if book.get("catalogue_end") in urls and chapters[-1]["url"] != book["catalogue_end"]:
        raise ValueError("目录末章与网站标注不一致，已停止发布")
    book["latest"] = site.get_latest_chapter(chapters)
    if progress:
        progress(book, chapters, True, {})
    return site, book, chapters


class Engine:
    # Manual verification waits separately so it cannot hold up queued downloads.
    def __init__(self, store, network=Network, verifier=verify, *, assistant=None):
        self.s = store
        self.network = network
        self.verifier = verifier
        self.assistant = assistant
        self.confirmations = {}
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(1)
        self.verification_pool = ThreadPoolExecutor(1)
        self.closing = False

    def start(self):
        for row in self.s.rows("SELECT id FROM jobs WHERE state IN ('queued','resuming') ORDER BY id"):
            self.pool.submit(self.run, row["id"])

    def close(self):
        self.closing = True
        self.verification_pool.shutdown(wait=True, cancel_futures=True)
        self.pool.shutdown(wait=True)

    def submit(self, url, fresh=False):
        url = normal(url)
        with self.lock:
            prev = self.s.one("SELECT * FROM jobs WHERE url=? ORDER BY id DESC LIMIT 1", url)
            if prev and prev["state"] in ACTIVE:
                return prev["id"]
            book = self.s.one("SELECT * FROM books WHERE url=? OR original=?", url, url)
            if book:
                other = self.s.one("SELECT id,state FROM jobs WHERE book=? ORDER BY id DESC LIMIT 1", book["id"])
                if other and other["state"] in ACTIVE:
                    return other["id"]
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
                "pause": ("paused", ("analyzing", "running", "resuming", "queued")),
                "resume": ("resuming", ("paused", "failed")),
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
            if state == "verification_queued":
                self.verification_pool.submit(self.run, job, True)
            elif state == "resuming":
                self.pool.submit(self.run, job)

    def check(self, job, states=("analyzing", "running")):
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

            def rejected():
                confirmation.clear()
                self.s.execute("""UPDATE jobs SET error='网站仍显示验证内容，请在当前窗口完成验证后继续。'
                               WHERE id=? AND state='verifying'""", job)

            self.verifier(net, url, opened, confirmation.is_set,
                          lambda: self.check(job, VERIFY_WINDOW), rejected=rejected)
            self.check(job, VERIFY_WINDOW)
            with self.s.db() as db:
                if not db.execute("""UPDATE jobs SET state='resuming',error='',
                                   verification_url=NULL WHERE id=? AND state='verifying'""", (job,)).rowcount:
                    raise Stopped()
        finally:
            with self.lock:
                self.confirmations.pop(job, None)

    def run(self, job, manual=False, net=None):
        try:
            with self.s.db() as db:
                if manual:
                    claimed = db.execute("""UPDATE jobs SET state='verification_opening'
                                         WHERE id=? AND state='verification_queued'""", (job,))
                else:
                    claimed = db.execute("""UPDATE jobs SET state='analyzing',error='',speed=0,failed=0
                                         WHERE id=? AND state IN ('queued','resuming')""", (job,))
                if not claimed.rowcount:
                    return
            net = net or self.network()
            if manual:
                self.verify_job(job, net)
                self.pool.submit(self.run, job, False, net)
                net = None
            else:
                self.download(job, net)
        except HumanVerification as exc:
            self.s.execute("""UPDATE jobs SET state='verification_required',verification_url=?,error=?,speed=0
                           WHERE id=? AND state IN ('analyzing','running','verification_opening','verifying')""",
                           normal(exc.url), str(exc), job)
        except VerificationInterrupted as exc:
            self.s.execute("""UPDATE jobs SET state='verification_required',error=?,speed=0
                           WHERE id=? AND state IN ('verification_opening','verifying')""", str(exc), job)
        except Stopped:
            self.s.execute("""UPDATE jobs SET state='resuming'
                           WHERE id=? AND state IN ('analyzing','running')""", job)
            self.s.execute("""UPDATE jobs SET state='verification_required',error='验证窗口已关闭，请重新打开。'
                           WHERE id=? AND state IN ('verification_opening','verifying')""", job)
        except Exception as exc:
            message = error_text(exc)
            log.error("任务 %s 失败 (%s): %s", job, type(exc).__name__, message)
            self.s.execute("""UPDATE jobs SET state='failed',error=?,speed=0,verification_url=NULL
                           WHERE id=? AND state IN ('analyzing','running',
                                                    'verification_opening','verifying')""",
                           message, job)
        finally:
            if net:
                net.close()

    def download(self, job, net):
        row = self.s.one("SELECT * FROM jobs WHERE id=?", job)
        check = lambda: self.check(job)
        snapshot = None
        if row.get("snapshot"):
            try:
                saved = json.loads(row["snapshot"])
                if saved.get("book") and saved.get("chapters"):
                    snapshot = saved
            except (TypeError, ValueError):
                snapshot = None

        def save_snapshot(book, chapters, complete, cursor):
            data = json.dumps({"book": book, "chapters": chapters, "complete": complete, "cursor": cursor},
                              ensure_ascii=False, separators=(",", ":"))
            self.s.execute("UPDATE jobs SET snapshot=?,book=?,title=?,total=? WHERE id=?",
                           data, book["id"], book["title"], len(chapters), job)

        check()
        site, book, chapters = discover(net, row["url"], check, save_snapshot, snapshot, self.s, self.assistant)
        end = book.get("catalogue_end")
        clean = Cleaner(book)
        bid = book["id"]
        with self.lock, self.s.db() as db:
            active = ",".join("?" for _ in ACTIVE)
            if db.execute(f"SELECT 1 FROM jobs WHERE book=? AND id<? AND state IN ({active})",
                          (bid, job, *ACTIVE)).fetchone():
                db.execute("UPDATE jobs SET state='cancelled',error='该书已有任务' WHERE id=?", (job,))
                return
            if not db.execute("UPDATE jobs SET state='running' WHERE id=? AND state='analyzing'",
                              (job,)).rowcount:
                raise Stopped()
        old = self.s.one("SELECT * FROM books WHERE id=?", bid)
        if old:
            book["alias"] = old["alias"]
        saved = self.s.rows("SELECT *,0 AS task FROM chapters WHERE book=? ORDER BY pos", bid)
        # A truncated directory can reuse the last complete chain when its prefix and end still match.
        if (not row["fresh"] and end and len(saved) > len(chapters) and saved[-1]["url"] == end
                and all(a["url"] == b["url"] for a, b in zip(chapters, saved))):
            for item in saved[len(chapters):]:
                chapters.append(dict(id=item["id"], url=item["url"], title=item["title"], index=len(chapters)))
            save_snapshot(book, chapters, True, {})
        saved += self.s.rows("SELECT * FROM cache WHERE book=?", bid)
        index = {key: r for r in saved for key in (r["id"], r["url"])}
        start = time.monotonic()
        count = size = 0
        errors = []
        ready = []
        partial = json.loads(row["partial"] or "{}")
        chapter_urls = {ch["url"] for ch in chapters} if end else None
        for pos, ch in enumerate(chapters):
            check()
            ch.pop("sha", None)
            extend = end and pos == len(chapters) - 1 and ch["url"] != end
            item = index.get(ch["id"]) or index.get(ch["url"])
            if item and (not row["fresh"] or item["task"] == job):
                try:
                    cached = self.s.read(item["sha"])
                    cleaned = clean(cached)
                    if INCOMPLETE.search(cleaned):
                        log.warning("任务 %s 目录第 %s 条原网页含转码提示，已保留原文", job, pos + 1)
                    ch["sha"] = item["sha"] if cleaned == cached else self.s.stage(bid, ch, cleaned, job)
                except (OSError, ValueError):
                    pass
            if "sha" not in ch or extend or not ch["title"]:
                try:
                    part_state = partial.get(ch["id"], {})
                    cursor = part_state.get("cursor", {})
                    first = site.page(net, cursor.get("next") or ch["url"])
                    ch["title"] = ch["title"] or part_state.get("title", "")
                    ch["title"] = ch["title"] or site.chapter_title(first[1])
                    text = part_state.get("text", [])
                    for address, part in pages(site, net, first, site.next_body, check, 80,
                                               cursor=cursor, kind="chapter"):
                        if "sha" not in ch:
                            text.append(chapter_text(site, part))
                            if cursor["next"]:
                                partial[ch["id"]] = dict(cursor=cursor.copy(), text=text, title=ch["title"])
                                self.s.execute("UPDATE jobs SET partial=? WHERE id=?",
                                               json.dumps(partial, ensure_ascii=False), job)
                    if extend:
                        following = site.following_chapter(address, part)
                        if not following or following in chapter_urls or len(chapters) >= 10000:
                            raise ValueError("在到达站点末章前无法继续目录，已保留旧版")
                    if "sha" not in ch:
                        body = clean("\n".join(text))
                        if INCOMPLETE.search(body):
                            log.warning("任务 %s 目录第 %s 条原网页含转码提示，已保留原文", job, pos + 1)
                        ch["sha"] = self.s.stage(bid, ch, body, job)
                        size += len(body.encode())
                    if extend:
                        # Some directories only expose the first page in HTML.
                        chapter_urls.add(following)
                        chapters.append(dict(id=digest(following)[:24], url=following,
                                             title="", index=len(chapters)))
                        save_snapshot(book, chapters, True, {})
                    if partial.pop(ch["id"], None):
                        self.s.execute("UPDATE jobs SET partial=? WHERE id=?",
                                       json.dumps(partial, ensure_ascii=False), job)
                except (Stopped, HumanVerification):
                    raise
                except Exception as exc:
                    errors.append(f'{ch["title"]}：{error_text(exc)}')
                    self.s.execute("UPDATE jobs SET failed=?,error=? WHERE id=?",
                                   len(errors), "\n".join(errors)[:800], job)
                    if len(errors) >= 3 or getattr(getattr(exc, "response", None), "status_code", 0) in (401,403,429) or "受限" in str(exc) or "限制" in str(exc):
                        break
                    continue
            count += 1
            ready.append(ch)
            if size or count % 100 == 0 or count == len(chapters):
                self.s.execute("UPDATE jobs SET done=max(done,?),speed=? WHERE id=? AND state='running'", count,
                               size / (time.monotonic() - start + .001), job)
        if errors:
            raise ValueError("\n".join(errors))
        check()
        if old and len(ready) < old["total"]:
            self.s.execute("UPDATE jobs SET snapshot=NULL WHERE id=?", job)
            raise ValueError("目录比已有版本短，已保留旧版，请检查目录后重试")
        book["latest"] = site.get_latest_chapter(ready)
        self.s.publish(job, book, ready)
