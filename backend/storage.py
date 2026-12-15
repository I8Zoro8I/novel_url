import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from html import escape
from pathlib import Path


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def now():
    return time.time_ns() // 1_000_000


class Store:
    def __init__(self, directory):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            for file in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                version = int(file.stem)
                if db.execute("PRAGMA user_version").fetchone()[0] < version:
                    db.executescript("BEGIN;\n" + file.read_text("utf8") +
                                     f"\nPRAGMA user_version={version};\nCOMMIT;")
            db.execute("UPDATE jobs SET state='queued' WHERE state='running'")
            db.execute("""UPDATE jobs SET state='verification_required',speed=0,
                       error='验证窗口已关闭，请重新打开。'
                       WHERE state IN ('verification_queued','verification_opening','verifying')""")
            for name in ("token", "library"):
                db.execute("INSERT OR IGNORE INTO config VALUES(?,?)", (name, secrets.token_urlsafe(18)))
            self.config = dict(db.execute("SELECT * FROM config"))
        self.collect()

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.root / "library.sqlite", timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def rows(self, sql, *args):
        with self.db() as db:
            return [dict(r) for r in db.execute(sql, args)]

    def one(self, sql, *args):
        rows = self.rows(sql, *args)
        return rows[0] if rows else None

    def execute(self, sql, *args):
        with self.db() as db:
            return db.execute(sql, args).lastrowid

    def collect(self):
        # Run before starting the worker. Only committed versions and resume data survive.
        keep = {b["version"] for b in self.rows("SELECT version FROM books")}
        hashes = {r["sha"] for r in self.rows("SELECT sha FROM chapters UNION SELECT sha FROM cache")}
        for path in (self.root / "exports").glob("*"):
            if path.name not in keep and path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
        for path in (self.root / "objects").glob("*"):
            if path.name not in hashes:
                path.unlink(missing_ok=True)

    def read(self, sha):
        data = (self.root / "objects" / sha).read_text("utf8")
        if digest(data) != sha:
            raise ValueError("章节校验失败，请重新更新")
        return data

    def stage(self, book, item, text, task):
        sha = digest(text)
        folder = self.root / "objects"
        folder.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            f.write(text.encode())
            f.flush()
            os.fsync(f.fileno())
        if hashlib.sha256(Path(f.name).read_bytes()).hexdigest() != sha:
            raise ValueError("写入校验失败")
        os.replace(f.name, folder / sha)
        self.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?,?,?)",
                     book, item["id"], item["url"], sha, task)
        return sha

    def publish(self, job, book, chapters, duplicates):
        version = secrets.token_hex(12)
        folder = self.root / "exports" / version
        folder.mkdir(parents=True)
        title = book["alias"] or book["title"]
        with (folder / "book.txt").open("w", encoding="utf-8-sig") as txt, \
                (folder / "book.html").open("w", encoding="utf8") as html:
            txt.write(title + "\n" + book["author"] + "\n")
            html.write('<!doctype html><html lang="zh"><meta charset="utf-8">'
                       '<meta name="viewport" content="width=device-width,initial-scale=1">'
                       '<style>body{max-width:38em;margin:auto;padding:1em;font:20px/1.9 serif;'
                       'background:#faf6ec;color:#302e29}article{white-space:pre-wrap}'
                       'a{color:#28645a} nav a{display:block}</style>'
                       f'<title>{escape(title)}</title><h1 id="top">{escape(title)}</h1>'
                       f'<p>{escape(book["author"])}</p><nav>')
            for i, ch in enumerate(chapters):
                html.write(f'<a href="#c{i}">{escape(ch["title"])}</a>')
            html.write("</nav>")
            for i, ch in enumerate(chapters):
                body = self.read(ch["sha"])
                txt.write(f'\n\n{ch["title"]}\n\n{body}\n')
                html.write(f'<h2 id="c{i}">{escape(ch["title"])}</h2>'
                           f'<article>{escape(body)}</article><a href="#top">返回目录</a>')
            html.write("</html>")
            for f in (txt, html):
                f.flush()
                os.fsync(f.fileno())
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("UPDATE jobs SET state='complete',speed=0 WHERE id=? AND state='running'",
                              (job,)).rowcount:
                return
            book.update(version=version, updated=now(), total=len(chapters))
            db.execute("""INSERT INTO books(id,url,original,title,author,summary,cover,site,
                       updated,version,total,latest) VALUES(:id,:url,:original,:title,:author,
                       :summary,:cover,:site,:updated,:version,:total,:latest)
                       ON CONFLICT(id) DO UPDATE SET title=:title,author=:author,summary=:summary,
                       cover=:cover,site=:site,updated=:updated,version=:version,total=:total,
                       latest=:latest""", book)
            db.execute("DELETE FROM chapters WHERE book=?", (book["id"],))
            db.executemany("INSERT INTO chapters VALUES(?,?,?,?,?,?)", (
                (book["id"], ch["id"], i, ch["title"], ch["url"], ch["sha"])
                for i, ch in enumerate(chapters)))
            db.execute("DELETE FROM cache WHERE book=?", (book["id"],))

            db.executemany("INSERT OR REPLACE INTO cache VALUES(?,?,?,?,?)", (
                (book["id"], ch["id"], ch["url"], ch["sha"], job) for ch in duplicates))

    def merge(self, changes, since):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for change in changes:
                db.execute("""INSERT INTO states VALUES(?,?,?,?,(SELECT coalesce(max(revision),0)+1 FROM states)) ON CONFLICT(key) DO UPDATE
                    SET value=excluded.value,stamp=excluded.stamp,device=excluded.device,revision=excluded.revision
                    WHERE (excluded.stamp,excluded.device)>(states.stamp,states.device)""",
                           (change.key, json.dumps(change.value), change.stamp, change.device))
            return [dict(r) | {"value": json.loads(r["value"])} for r in
                    db.execute("SELECT * FROM states WHERE revision>?", (since,))]
