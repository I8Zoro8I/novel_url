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
            for name in names:
                source = zipped.read(name).decode("utf8")
                source_file = Path(tempfile.mktemp(suffix=".js"))
                source_file.write_text(source, encoding="utf-8")
                self.addCleanup(source_file.unlink, missing_ok=True)
                self.assertEqual(subprocess.run(["node", "--check", str(source_file)],
                                                text=True, capture_output=True).returncode, 0)
                result = subprocess.run(["node", str(source_file)], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = source.splitlines()
                blocks = []
                cursor = 0
                while cursor < len(lines):
                    self.assertTrue(lines[cursor].startswith("//"))
                    comments = []
                    while cursor < len(lines) and lines[cursor].startswith("//"):
                        comments.append(lines[cursor][2:])
                        cursor += 1
                    self.assertLessEqual(len(comments), 2)
                    start = cursor
                    while cursor < len(lines) and not lines[cursor].startswith("//"):
                        cursor += 1
                    blocks.append(("\n".join(comments), "\n".join(lines[start:cursor]).strip()))
                self.assertTrue(blocks)
                for text, code in blocks:
                    self.assertGreater(sum(not char.isspace() for char in code),
                                       sum(not char.isspace() for char in text))
        self.assertEqual(self.c.patch(path, json={"alias": "新", "category": "文"}).json()["alias"], "新")
        self.assertEqual(self.c.delete(path).status_code, 200)
        self.assertFalse(self.c.get("/api/books").json())

    def test_large_js_export_keeps_chapter_ranges_in_zip_order(self):
        chapter = {"title": "Chapter", "sha": self.s.stage(
            "book", {"id": "chapter", "url": URL}, "Example body.", 1)}
        book = {"alias": "", "title": "Book", "author": "", "version": "test"}
        path = grouped_export(self.s, book, [chapter] * 1001, "js", 100)
        ranges = [(i, min(i + 99, 1001)) for i in range(1, 1002, 100)]
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), [
                f"Book_{first:04d}-{last:04d}.js" for first, last in ranges
            ])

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
