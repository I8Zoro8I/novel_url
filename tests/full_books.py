"""Run full downloads against an isolated, persistent acceptance library."""
import argparse
import logging
from functools import partial
from html import escape
from pathlib import Path

from backend.crawler.heuristics import INCOMPLETE
from backend.crawler.engine import Engine
from backend.crawler.network import Network
from backend.storage import Store


def verify_book(store, result, *, source_warnings=()):
    assert result["state"] == "complete", (result["state"], result["error"])
    book = store.one("SELECT * FROM books WHERE id=?", result["book"])
    rows = store.rows("SELECT * FROM chapters WHERE book=? ORDER BY pos", book["id"])
    assert len(rows) == book["total"] == result["done"] == result["total"] > 0
    assert not result["failed"]
    assert len({row["url"] for row in rows}) == len(rows)
    folder = store.root / "exports" / book["version"]
    txt = (folder / "book.txt").read_text("utf-8-sig")
    html = (folder / "book.html").read_text("utf8")
    offsets = [0, 0]
    warnings = []
    for i, ch in enumerate(rows):
        text = store.read(ch["sha"])
        assert ch["pos"] == i and ch["title"] and text, i
        if INCOMPLETE.search(text):
            warnings.append(i + 1)
        for k, (output, block) in enumerate((
                (txt, f'\n\n{ch["title"]}\n\n{text}\n'),
                (html, f'<h2 id="c{i}">{escape(ch["title"])}</h2><article>{escape(text)}</article>'))):
            offsets[k] = output.index(block, offsets[k]) + len(block)
    assert offsets[0] == len(txt) and html.count("<article>") == len(rows)
    assert warnings == list(source_warnings), warnings
    print("OK", result["url"], book["title"], len(rows), folder, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--system-proxy", action="store_true")
    parser.add_argument("urls", nargs="+")
    args = parser.parse_args()
    if (args.data / "library.sqlite").exists():
        parser.error("请选择全新的验收书库目录")
    store = Store(args.data)
    engine = Engine(store, partial(Network, system_proxy=args.system_proxy))
    failures = 0
    logging.basicConfig(level=logging.CRITICAL)
    try:
        for url in args.urls:
            job = engine.submit(url)
            engine.pool.submit(lambda: None).result()
            result = store.one("SELECT * FROM jobs WHERE id=?", job)
            if result["state"] != "complete":
                print(result["state"], url, result["error"], flush=True)
                failures += 1
                continue
            verify_book(store, result)
    finally:
        engine.close()
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
