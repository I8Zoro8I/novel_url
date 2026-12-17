import io
import re
import tempfile
import unittest
import zipfile
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api import create
from backend.crawler.engine import Engine
from backend.export import grouped_export
from backend.storage import Store, digest
from tests.test_engine import Fake, URL


def verify_js_payload(source):
    lines = iter(source.removesuffix("\n").split("\n"))
    line = next(lines, None)
    chunks = []
    while line is not None:
        comments = []
        while line is not None and line.startswith(("// ", "//+")):
            comments.append(line)
            chunks.append(line)
            line = next(lines, None)
        assert 1 <= len(comments) <= 2
        assert line is not None and line.startswith("void ")
        code = []
        while line is not None and not line.startswith("//"):
            code.append(line)
            line = next(lines, None)
        code = "\n".join(code)
        assert code.isascii() and "const fragment" not in code and code.endswith("}();")
        sizes = lambda value: (len("".join(value.split())), len(set("".join(value.split()))))
        assert all(a > b for a, b in zip(sizes(code), sizes("".join(comments))))
    payload = "".join(("\n" if i and line.startswith("// ") else "") + line[3:]
                      for i, line in enumerate(chunks))
    return re.sub(r"\\(\\|u202[89])",
                  lambda match: {"\\": "\\", "u2028": "\u2028", "u2029": "\u2029"}[match[1]],
                  payload)


class API(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = Store(temp.name)
        self.e = Engine(self.s, Fake)
        self.c = self.enterContext(TestClient(create(self.s, self.e)))
        self.assertEqual(self.c.get("/api/books").status_code, 401)
        self.c.headers["Authorization"] = "Bearer " + self.s.config["token"]

    def test_flow(self):
        self.assertEqual(self.c.post("/api/jobs", json={"url": URL}).status_code, 200)
        self.e.pool.submit(lambda: None).result()
        b = self.c.get("/api/books").json()[0]
        path = "/api/books/" + b["id"]
        detail = self.c.get(path).json()
        self.assertEqual(detail["description"], b["summary"])
        self.assertEqual(detail["source_url"], URL)
        self.assertEqual([c["index"] for c in detail["chapters"]], [0, 1, 2])
        ch = detail["chapters"][0]
        sha = ch["sha"]
        self.assertEqual(digest(self.c.post("/api/bodies", json={"hashes": [sha]}).json()[sha]), sha)
        for ext in ["txt", "html"]:
            self.assertIn("正文1", self.c.get(path + "/export/" + ext).content.decode("utf8"))
        response = self.c.get(path + "/export/js?group=2")
        self.assertEqual(response.status_code, 200)
        archive = Path(tempfile.mktemp(suffix=".zip"))
        archive.write_bytes(response.content)
        self.addCleanup(archive.unlink, missing_ok=True)
        with zipfile.ZipFile(archive) as zipped:
            names = sorted(zipped.namelist())
            self.assertEqual(len(names), 2)
            self.assertTrue(all(name.endswith(".js") for name in names))
            reconstructed = []
            for name in names:
                source = zipped.read(name).decode("utf8")
                source_file = Path(tempfile.mktemp(suffix=".js"))
                source_file.write_text(source, encoding="utf-8")
                self.addCleanup(source_file.unlink, missing_ok=True)
                self.assertEqual(subprocess.run(["node", "--check", str(source_file)],
                                                text=True, capture_output=True).returncode, 0)
                result = subprocess.run(["node", str(source_file)], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                reconstructed.append(verify_js_payload(source))
            self.assertEqual("".join(reconstructed),
                             self.c.get(path + "/export/txt").content.decode("utf-8-sig").replace("\r\n", "\n"))
        grouped_txt = self.c.get(path + "/export/txt?group=2")
        self.assertEqual(grouped_txt.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(grouped_txt.content)) as zipped:
            first, last = [zipped.read(name).decode("utf-8-sig") for name in zipped.namelist()]
        self.assertIn("正文1", first)
        self.assertIn("正文2", first)
        self.assertNotIn("正文3", first)
        self.assertIn("正文3", last)
        self.assertNotIn("正文2", last)
        self.assertEqual(self.c.patch(path, json={"alias": "新", "category": "文"}).json()["alias"], "新")
        self.assertEqual(self.c.delete(path).status_code, 200)
        self.assertFalse(self.c.get("/api/books").json())

    def test_large_js_export_keeps_chapter_ranges_in_zip_order(self):
        body = "Example body. */ \\u2028 \u2028 \u2029 " + "".join(map(chr, range(0x4E00, 0x4E80)))
        chapter = {"title": "Chapter", "sha": digest(body)}
        book = {"alias": "", "title": "Book", "author": "", "version": "test"}
        txt = self.s.root / "exports" / "test" / "book.txt"
        txt.parent.mkdir(parents=True)
        original = "Book\n\n" + f"\n\nChapter\n\n{body}\n" * 1001
        txt.write_text(original, encoding="utf-8-sig")
        path = grouped_export(self.s, book, [chapter] * 1001, "js", 100)
        ranges = [(i, min(i + 99, 1001)) for i in range(1, 1002, 100)]
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), [
                f"Book_{first:04d}-{last:04d}.js" for first, last in ranges
            ])
            self.assertEqual("".join(verify_js_payload(archive.read(name).decode("utf8"))
                                     for name in archive.namelist()), original)

    def test_devices(self):
        key = "progress:" + "0" * 24

        def sync(since, *states):
            return self.c.post("/api/sync", json=dict(since=since, changes=list(states))).json()

        a = dict(key=key, value={"pos": .7}, stamp=50, device="pc")
        old = dict(a, stamp=49, device="phone", value={"pos": .2})
        mark = dict(key="mark:" + "0"*24 + ":a", stamp=22, value={"pos": .3}, device="phone")
        cursor = sync(0, a)["cursor"]
        self.assertEqual(sync(cursor, a, old)["changes"], [])
        self.assertEqual(sync(cursor, mark)["changes"][0]["key"], mark["key"])
        self.assertEqual(sync(0)["changes"][0]["value"]["pos"], .7)
        sync(0, dict(mark, stamp=60, value=None))
        self.assertIsNone(sync(0)["changes"][1]["value"])
