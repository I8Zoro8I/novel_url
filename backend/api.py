import json
import logging
import secrets
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Depends, Header, HTTPException, APIRouter, Request, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .crawler.engine import ACTIVE, VERIFY_STATES, Engine
from .crawler.registry import SITES, configure, rules_for
from .export import grouped_export
from .storage import Store, now


class Download(BaseModel):
    url: str = Field(max_length=4096)
    fresh: bool = False


class Edit(BaseModel):
    alias: str = Field(max_length=160)
    category: str = Field(max_length=60)


class State(BaseModel):
    key: str = Field(pattern=r"^(settings|(?:progress|favorite):[a-f0-9]{24}|mark:[a-f0-9]{24}:[a-z0-9-]{1,80})$")
    value: dict | bool | None
    stamp: int = Field(ge=0, le=9007199254740991)
    device: str = Field(max_length=80)


class Sync(BaseModel):
    since: int = Field(ge=0, default=0)
    changes: list[State] = Field(default_factory=list, max_length=5000)


class Batch(BaseModel):
    hashes: list[str] = Field(max_length=12)


def create(store: Store, engine=None, addresses=(), downloads=()):
    engine = engine or Engine(store)
    configure(rules_for(store))

    @asynccontextmanager
    async def lifespan(app):
        engine.start()
        try:
            for url in downloads:
                engine.submit(url)
            yield
        finally:
            engine.close()

    app = FastAPI(title="拾卷", version="1.1.7", lifespan=lifespan, redoc_url=None)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, 400)

    @app.exception_handler(Exception)
    async def error(request, exc):
        logging.exception("服务异常")
        return JSONResponse({"detail": "服务异常，请查看 PC 日志"}, 500)

    def authorize(authorization: str = Header("")):
        expected = "Bearer " + store.config["token"]
        if not secrets.compare_digest(authorization.encode(), expected.encode()):
            raise HTTPException(401, "请检查 PC 连接码")

    api = APIRouter(prefix="/api", dependencies=[Depends(authorize)])

    def find(bid):
        row = store.one("SELECT * FROM books WHERE id=?", bid)
        if not row:
            raise HTTPException(404, "书籍尚未下载或已删除")
        return row

    @api.get("/info")
    def info():
        return dict(library=store.config["library"], addresses=addresses, time=now(),
                    parsers=[dict(name=s.name, hosts=s.hosts) for s in SITES])

    @api.get("/rules")
    def rules():
        return rules_for(store)

    @api.put("/rules")
    def save_rules(body: list[dict[str, str]]):
        with engine.lock:
            if store.one("""SELECT 1 FROM jobs WHERE state IN
                         ('queued','analyzing','resuming','running',
                          'verification_queued','verification_opening','verifying')"""):
                raise HTTPException(409, "请先暂停正在运行的任务")
            configure(body)
            store.execute("INSERT OR REPLACE INTO config VALUES('rules',?)", json.dumps(body))
        return body

    @api.get("/books")
    def books():
        return store.rows("SELECT * FROM books ORDER BY updated DESC")

    @api.get("/books/{bid}")
    def detail(bid: str):
        with store.db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM books WHERE id=?", (bid,)).fetchone()
            if row is None:
                raise HTTPException(404, "未找到书籍")
            return dict(row) | {"description": row["summary"], "source_url": row["url"],
                "chapters": [dict(c) for c in db.execute(
                'SELECT id,title,url,sha,pos AS "index" FROM chapters WHERE book=? ORDER BY pos', (bid,))],
                "path": str(store.root / "exports" / row["version"])}

    @api.patch("/books/{bid}")
    def edit(bid: str, body: Edit):
        find(bid)
        store.execute("UPDATE books SET alias=?,category=?,updated=? WHERE id=?",
                      body.alias.strip(), body.category.strip(), now(), bid)
        return find(bid)

    @api.delete("/books/{bid}")
    def delete(bid: str):
        with engine.lock, store.db() as db:
            book = find(bid)
            db.execute("BEGIN IMMEDIATE")
            active = ",".join("?" for _ in ACTIVE)
            if db.execute(f"""SELECT 1 FROM jobs WHERE state IN ({active})
                            AND (book=? OR url=?)""", (*ACTIVE, bid, book["url"])).fetchone():
                raise HTTPException(409, "请先取消该书下载任务")
            db.execute("DELETE FROM books WHERE id=?", (bid,))
            db.execute("DELETE FROM cache WHERE book=?", (bid,))
            db.execute("DELETE FROM jobs WHERE book=?", (bid,))
        shutil.rmtree(store.root / "exports" / book["version"], ignore_errors=True)
        return {"deleted": bid}

    @api.get("/books/{bid}/export/{fmt}")
    def export(bid: str, fmt: Literal["txt", "html", "js"],
               group: int | None = Query(None, ge=1, le=10000)):
        row = find(bid)
        if fmt == "js" or group is not None:
            if fmt not in ("txt", "js") or group is None:
                raise HTTPException(400, "分组导出只支持 TXT 或 JS，并需要章节数")
            chapters = store.rows(
                "SELECT id,title,url,sha,pos FROM chapters WHERE book=? ORDER BY pos", bid)
            path = grouped_export(store, row, chapters, fmt, group)
            return FileResponse(path, filename=path.name)
        path = store.root / "exports" / row["version"] / ("book." + fmt)
        return FileResponse(path, filename=(row["alias"] or row["title"]) + "." + fmt)

    @api.post("/bodies")
    def bodies(batch: Batch):
        result = {}
        for sha in batch.hashes:
            if not store.one("SELECT 1 FROM chapters WHERE sha=? LIMIT 1", sha):
                raise HTTPException(409, "章节版本已变化，请重新同步")
            result[sha] = store.read(sha)
        return result

    @api.get("/jobs")
    def jobs():
        rows = store.rows("""SELECT id,url,book,title,state,fresh,done,total,failed,speed,error
                          FROM jobs ORDER BY id DESC LIMIT 200""")
        names = {"queued": "pending", "running": "downloading", "complete": "completed"}
        for row in rows:
            status = row["state"]
            if status in VERIFY_STATES:
                row.update(state="waiting_verification", verification_phase=status)
            else:
                row["state"] = names.get(status, status)
        return rows

    @api.post("/jobs")
    def submit(body: Download):
        return {"id": engine.submit(body.url, body.fresh)}

    @api.post("/jobs/{jid}/{action}")
    def control(jid: int, action: Literal["pause", "resume", "cancel", "verify", "verified", "defer_verification"],
                request: Request):
        if action in ("verify", "verified", "defer_verification") and (
                not request.client or request.client.host not in ("127.0.0.1", "::1")):
            raise HTTPException(403, "请在运行拾卷的电脑上打开本机书库完成验证")
        engine.control(jid, action)
        return {"id": jid}

    @api.post("/sync")
    def sync(body: Sync):
        changes = store.merge(body.changes, body.since)
        return dict(changes=changes, cursor=max((c["revision"] for c in changes), default=body.since))

    app.include_router(api)
    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "pc-web", html=True))
    return app
