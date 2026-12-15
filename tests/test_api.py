import tempfile
import unittest

from fastapi.testclient import TestClient

from backend.api import create
from backend.crawler.engine import Engine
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
        self.assertEqual(self.c.patch(path, json={"alias": "新", "category": "文"}).json()["alias"], "新")
        self.assertEqual(self.c.delete(path).status_code, 200)
        self.assertFalse(self.c.get("/api/books").json())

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
