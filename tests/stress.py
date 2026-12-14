"""Run separately with python -m tests.stress [chapter_count]."""
import sys
import tempfile
import time
from pathlib import Path
from backend.storage import Store
from backend.crawler.engine import Engine
from tests.test_engine import Fake, URL


def stress(count):
    net = Fake()
    net.items = list(range(count))
    net.extra = {i: str(i) + "夜雨灯前翻旧卷。" * 250 for i in net.items}
    with tempfile.TemporaryDirectory() as path:
        store = Store(path)
        engine = Engine(store, lambda: net)
        for round_no in range(2):
            start = time.monotonic()
            net.calls.clear()
            job = engine.submit(URL)
            engine.pool.submit(lambda: None).result()
            row = store.one("SELECT * FROM jobs WHERE id=?", job)
            assert row["state"] == "complete", row
            assert row["done"] == count
            assert len(net.calls) == (1 if round_no else count + 1)
            version = store.one("SELECT version FROM books")["version"]
            size = (Path(path) / "exports" / version / "book.txt").stat().st_size
            print(count, "chapters", len(net.calls), "requests", size, "bytes",
                  round(time.monotonic()-start, 2), "seconds", flush=True)
        engine.close()


if __name__ == "__main__":
    stress(int(sys.argv[1]) if len(sys.argv) > 1 else 3000)
