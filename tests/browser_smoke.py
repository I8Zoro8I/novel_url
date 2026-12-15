"""Run tests/browser.cjs with an ephemeral local service and synthetic book."""
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

from backend.api import create
from backend.crawler.engine import Engine
from backend.storage import Store
from tests.test_engine import Fake, URL


def main():
    with tempfile.TemporaryDirectory() as directory, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        store = Store(directory)
        engine = Engine(store, Fake)
        job = engine.submit(URL)
        engine.pool.submit(lambda: None).result(timeout=10)
        assert store.one("SELECT state FROM jobs WHERE id=?", job)["state"] == "complete"
        server = uvicorn.Server(uvicorn.Config(create(store, engine), log_level="warning"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise TimeoutError("Local test server did not start")
                time.sleep(.05)
            env = dict(os.environ, TEST_HOST=f"http://127.0.0.1:{sock.getsockname()[1]}",
                       TEST_TOKEN=store.config["token"])
            subprocess.run(["node", Path(__file__).with_name("browser.cjs")],
                           env=env, check=True, timeout=120)
        finally:
            server.should_exit = True
            worker.join()


if __name__ == "__main__":
    main()
