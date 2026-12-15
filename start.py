import argparse
import logging
import os
import socket
import threading
import webbrowser
from functools import partial
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn
from backend.api import create
from backend.crawler.engine import Engine
from backend.crawler.network import Network
from backend.storage import Store


def main():
    parser = argparse.ArgumentParser(description="拾卷 · 本地书库")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", default=os.getenv("NOVEL_DATA", Path(__file__).parent / "data"))
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--system-proxy", action="store_true", help="下载使用 Windows 或环境中的代理设置")
    parser.add_argument("--download", action="append", default=[], help="启动时添加小说网址，可重复指定")
    opt = parser.parse_args()
    root = Path(opt.data).resolve()
    root.mkdir(parents=True, exist_ok=True)
    # Hold the lock until process exit to avoid two workers sharing a library.
    guard = (root / "server.lock").open("a+b")
    if os.name == "nt":
        import msvcrt
        guard.seek(0)
        msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    logging.basicConfig(level=logging.WARNING, handlers=[
        RotatingFileHandler(root / "novel.log", maxBytes=2_000_000, backupCount=3, encoding="utf8"),
        logging.StreamHandler()])
    store = Store(root)
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        ips = []
    addr = [] if opt.local else [
        f"http://{ip}:{opt.port}" for ip in ips
        if not ip.startswith("127.")]
    local = f"http://127.0.0.1:{opt.port}/"
    print("拾卷  |  PC", local, "\n手机地址", "  ".join(addr) or "本机模式",
          "\n连接码", store.config["token"], "\n请仅在可信局域网使用，按 Ctrl+C 停止。", flush=True)
    engine = Engine(store, partial(Network, system_proxy=opt.system_proxy))
    app = create(store, engine=engine, addresses=addr, downloads=opt.download)
    if not opt.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(local + "#" + store.config["token"],)).start()
    uvicorn.run(app, host="127.0.0.1" if opt.local else "0.0.0.0", port=opt.port,
                access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
