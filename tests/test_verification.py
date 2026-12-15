import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import httpx
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from backend.api import create
from backend.crawler.challenge import HumanVerification, VerificationInterrupted
from backend.crawler.engine import Engine
from backend.crawler.network import Network
from backend.crawler.verification import BrowserSession, verify
from backend.storage import Store
from tests.test_engine import Fake, URL


class ProtectedBook(Fake):
    challenged = URL.replace("catalog", "2")
    verified = False

    def page(self, url):
        if url == self.challenged and not self.verified:
            self.calls.append(url)
            return url, BeautifulSoup("<title>人机验证</title>", "html.parser")
        return super().page(url)


class VerificationTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(folder)
        self.net = ProtectedBook()
        self.engine = Engine(self.store, lambda: self.net)
        self.addCleanup(self.engine.close)

    def drain(self):
        self.engine.pool.submit(lambda: None).result(timeout=5)
        self.engine.verification_pool.submit(lambda: None).result(timeout=5)
        self.engine.pool.submit(lambda: None).result(timeout=5)

    def row(self, job):
        return self.store.one("SELECT * FROM jobs WHERE id=?", job)

    def test_confirm_reuses_cached_chapters(self):
        ready = threading.Event()

        def verifier(net, url, opened, confirmed, check, **kwargs):
            self.assertEqual(url, self.net.challenged)
            opened()
            ready.set()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                check()
                if confirmed():
                    net.verified = True
                    return
                time.sleep(.01)
            self.fail("No verification confirmation received")

        self.engine.verifier = verifier
        job = self.engine.submit(URL, fresh=True)
        self.drain()
        self.assertEqual((self.row(job)["state"], self.row(job)["done"], self.row(job)["failed"]),
                         ("verification_required", 1, 0))
        self.assertFalse(self.store.rows("SELECT * FROM books"))
        self.assertEqual(self.engine.submit(URL), job)
        with self.assertRaises(ValueError):
            self.engine.control(job, "verified")
        self.net.calls.clear()
        self.engine.control(job, "verify")
        self.assertTrue(ready.wait(5))
        self.assertEqual(self.row(job)["state"], "verifying")
        self.assertEqual(self.net.calls, [])
        self.engine.control(job, "verified")
        self.drain()
        self.assertEqual((self.row(job)["state"], self.row(job)["done"], self.row(job)["verification_url"]),
                         ("complete", 3, None))
        self.assertEqual(self.net.calls, [self.net.challenged, URL.replace("catalog", "3")])

    def test_closed_window_can_reopen_or_cancel(self):
        def closed(net, url, opened, confirmed, check, **kwargs):
            opened()
            raise VerificationInterrupted("验证窗口已关闭")

        self.engine.verifier = closed
        job = self.engine.submit(URL)
        self.drain()
        self.engine.control(job, "verify")
        self.drain()
        self.assertEqual((self.row(job)["state"], self.row(job)["error"]),
                         ("verification_required", "验证窗口已关闭"))
        self.engine.control(job, "cancel")
        self.assertEqual((self.row(job)["state"], self.row(job)["verification_url"]), ("cancelled", None))

    def test_pausing_verification_window_releases_worker(self):
        ready = threading.Event()

        def verifier(net, url, opened, confirmed, check, **kwargs):
            opened()
            ready.set()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                check()
                time.sleep(.01)
            self.fail("Verification did not stop")

        self.engine.verifier = verifier
        job = self.engine.submit(URL)
        self.drain()
        self.engine.control(job, "verify")
        self.assertTrue(ready.wait(5))
        other = self.engine.submit("https://other.example/catalog")
        self.engine.pool.submit(lambda: None).result(timeout=5)
        self.assertEqual(self.row(other)["state"], "complete")
        self.assertEqual(self.row(job)["state"], "verifying")
        self.engine.control(job, "defer_verification")
        self.drain()
        self.assertEqual(self.row(job)["state"], "verification_required")

    def test_sms_login_and_slider_are_interactive_but_paywalls_stop(self):
        from backend.crawler.challenge import check_access
        for html in ('<input autocomplete="one-time-code">', '<title>登录</title>',
                     '<div class="slider-captcha"></div>', '<title>点选验证</title>'):
            with self.subTest(html=html), self.assertRaises(HumanVerification):
                check_access(URL, BeautifulSoup(html, "html.parser"))
        with self.assertRaisesRegex(ValueError, "访问限制"):
            check_access(URL, BeautifulSoup('<div class="paywall"><input type="password"></div>', "html.parser"))

    def test_restart_recovers_waiting_without_opening_window(self):
        job = self.store.execute("INSERT INTO jobs (url,state,verification_url) VALUES (?,?,?)",
                                 URL, "verifying", URL)
        restored = Store(self.store.root).one("SELECT * FROM jobs WHERE id=?", job)
        self.assertEqual((restored["state"], restored["verification_url"]), ("verification_required", URL))

    def test_verification_actions_are_local_only(self):
        app = create(self.store, self.engine)
        headers = {"Authorization": "Bearer " + self.store.config["token"]}
        remote = self.enterContext(TestClient(app, client=("192.168.1.20", 1234), headers=headers))
        local = TestClient(app, client=("127.0.0.1", 1234), headers=headers)
        job = remote.post("/api/jobs", json={"url": URL}).json()["id"]
        self.drain()
        self.assertEqual(remote.get("/api/jobs").json()[0]["state"], "waiting_verification")
        self.assertEqual(remote.get("/api/jobs").json()[0]["verification_phase"], "verification_required")
        self.assertNotIn("verification_url", remote.get("/api/jobs").json()[0])
        for action in ("verify", "verified", "defer_verification"):
            self.assertEqual(remote.post(f"/api/jobs/{job}/{action}").status_code, 403)
        def closed(*args, **kwargs):
            raise VerificationInterrupted("Closed")

        self.engine.verifier = closed
        self.assertEqual(local.post(f"/api/jobs/{job}/verify").status_code, 200)
        self.drain()

    def test_http_errors_only_pause_on_explicit_challenge(self):
        for code, headers, body, expected in (
            (403, {"cf-mitigated": "challenge"}, b"Please wait", HumanVerification),
            (403, {}, b"<title>Verify you are human</title>", HumanVerification),
            (403, {}, b"Forbidden", httpx.HTTPStatusError),
            (429, {}, b"Too many requests", httpx.HTTPStatusError),
            (401, {}, b"<title>Verify you are human</title>", HumanVerification),
            (403, {}, b"<form id='captcha'><input type='password'></form>", HumanVerification),
            (403, {}, b"<div class='paywall'></div>", ValueError),
        ):
            with self.subTest(code=code, body=body):
                net = Network()
                self.addCleanup(net.close)
                net.client.close()
                net.client = httpx.Client(transport=httpx.MockTransport(
                    lambda req: httpx.Response(404) if req.url.path == "/robots.txt"
                    else httpx.Response(code, headers=headers, content=body)))
                with (patch("backend.crawler.network.check_public"), patch("backend.crawler.network.time.sleep"),
                      self.assertRaises(expected) as result):
                    net.page(URL)
                self.assertEqual(isinstance(result.exception, HumanVerification), expected is HumanVerification)

    def test_browser_is_scoped_to_origin(self):
        browser = BrowserSession(URL)
        self.addCleanup(browser.close)
        self.assertTrue(browser.matches(URL + "/2"))
        for address in ("http://books.example/catalog", "https://other.example/catalog"):
            self.assertFalse(browser.matches(address))
            with self.assertRaises(ValueError):
                browser.request(address)

    def test_challenged_robots_must_be_checked_again_before_downloading(self):
        calls = []
        allow = False

        def get(req):
            calls.append(req.url.path)
            if not allow:
                return httpx.Response(403, headers={"cf-mitigated": "challenge"})
            return httpx.Response(200, content=b"User-agent: *\nDisallow: /catalog")

        net = Network()
        self.addCleanup(net.close)
        net.client.close()
        net.client = httpx.Client(transport=httpx.MockTransport(get))
        with patch("backend.crawler.network.check_public"), patch("backend.crawler.network.time.sleep"):
            with self.assertRaises(HumanVerification) as found:
                net.page(URL)
            self.assertEqual(found.exception.url, URL)
            self.assertEqual(calls, ["/robots.txt"])
            self.assertEqual(net.rules, {})
            allow = True
            with self.assertRaisesRegex(ValueError, "robots.txt 禁止访问"):
                net.page(URL)
        self.assertEqual(calls, ["/robots.txt"] * 2)


@unittest.skipUnless(os.getenv("TEST_RENDER"), "optional visible Edge verification")
class EdgeVerification(unittest.TestCase):
    def test_window_retains_http_only_session_after_form_submission(self):
        from playwright.sync_api import BrowserType

        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.headers.get("Cookie") == "visit=verified":
                    status, html = 200, b"<h1>Public book</h1>"
                else:
                    status = 403
                    html = b'<title>Verify you are human</title><form method="post"><button>Confirm</button></form>'
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html)

            def do_POST(self):
                self.send_response(303)
                self.send_header("Set-Cookie", "visit=verified; Path=/; HttpOnly")
                self.send_header("Location", "/book")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Site))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/book"
        browser = None
        launch = BrowserType.launch

        def capture(browser_type, **opts):
            nonlocal browser
            browser = launch(browser_type, **opts)
            return browser

        def submit_fixture():
            tab = browser.contexts[0].pages[0]
            tab.get_by_role("button", name="Confirm").click()
            tab.get_by_role("heading", name="Public book").wait_for(timeout=5000)

        net = Network()
        self.addCleanup(net.close)
        # Only this fixture permits a loopback origin and a random test port.
        with (patch.object(BrowserType, "launch", capture),
              patch("backend.crawler.verification.normal", side_effect=lambda u: u),
              patch("backend.crawler.verification.check_public"),
              patch.object(net, "allowed_delay", return_value=1)):
            verify(net, url, lambda: None, lambda: True, lambda: None, timeout=5, rejected=submit_fixture)
            self.assertTrue(browser.is_connected())
            self.assertEqual(net.browser.request(url + "/chapter")[0].status_code, 200)
            self.assertEqual(net.browser.page(url, net)[1].h1.text, "Public book")
        self.assertEqual(net.client.get(url).status_code, 403)
        net.close()
        self.assertFalse(browser.is_connected())
