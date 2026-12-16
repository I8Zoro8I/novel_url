import unittest
from unittest.mock import Mock, patch

import httpx

from backend.crawler.base import Adapter
from backend.crawler.challenge import HumanVerification
from backend.crawler.network import Network, NetworkError


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.net = Network()
        self.addCleanup(self.net.close)
        self.calls = []
        for name, value in (("time.sleep", None), ("socket.getaddrinfo", [
            (None, None, None, None, ("93.184.215.14", 0)),
        ])):
            mock = patch(f"backend.crawler.network.{name}", return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def transport(self, handler):
        def request(req):
            self.calls.append(str(req.url))
            return handler(req)

        self.net.client.close()
        self.net.client = httpx.Client(transport=httpx.MockTransport(request))

    def test_reset_during_robots_does_not_fetch_page(self):
        def reset(req):
            raise httpx.ConnectError("[WinError 10054] Connection reset", request=req)

        self.transport(reset)
        with self.assertRaisesRegex(NetworkError, r"读取 robots.txt.*www.qidiy.com.*HTTPS 连接被重置"):
            self.net.fetch("https://www.qidiy.com/book/109862/")
        self.assertEqual(self.calls, ["https://www.qidiy.com/robots.txt"] * 3)
        self.assertEqual(self.net.rules, {})

    def test_page_timeout_reported_separately(self):
        def fail_page(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(404)
            raise httpx.ReadTimeout("timed out", request=req)

        self.transport(fail_page)
        with self.assertRaisesRegex(NetworkError, r"打开页面.*books.example.*请求超时"):
            self.net.fetch("https://books.example/book/")
        self.assertEqual(self.calls, ["https://books.example/robots.txt"] +
                         ["https://books.example/book/"] * 3)

    def test_temporary_http_500_is_retried(self):
        responses = iter((
            httpx.Response(404),
            httpx.Response(500),
            httpx.Response(500),
            httpx.Response(200, content=b"book"),
        ))

        def flaky(req):
            return next(responses)

        self.transport(flaky)
        self.assertEqual(self.net.fetch("https://books.example/book")[1], b"book")
        self.assertEqual(self.calls, [
            "https://books.example/robots.txt",
            "https://books.example/book",
            "https://books.example/book",
            "https://books.example/book",
        ])

    def test_verified_browser_retries_temporary_http_500(self):
        url = "https://books.example/book"
        self.net.browser = Mock()
        self.net.browser.request.side_effect = [
            (httpx.Response(500), b""),
            (httpx.Response(200), b"book"),
        ]
        self.assertEqual(self.net.request(url, 1)[1], b"book")
        self.assertEqual(self.net.browser.request.call_count, 2)

    def test_explicit_challenge_is_not_retried(self):
        def challenge(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(503, headers={"cf-mitigated": "challenge"})

        self.transport(challenge)
        with self.assertRaises(HumanVerification):
            self.net.fetch("https://books.example/book")
        self.assertEqual(self.calls, [
            "https://books.example/robots.txt", "https://books.example/book",
        ])

    def test_redirected_robots_rules_are_cached_and_enforced(self):
        responses = {
            "https://books.example/robots.txt": httpx.Response(
                302, headers={"location": "https://rules.example/books.txt"}),
            "https://rules.example/books.txt": httpx.Response(200, content=b"User-agent: *\nDisallow: /restricted"),
            "https://books.example/book": httpx.Response(200, content=b"book"),
        }
        self.transport(lambda req: responses[str(req.url)])
        with self.assertRaisesRegex(ValueError, "robots.txt 禁止访问"):
            self.net.fetch("https://books.example/restricted")
        self.assertEqual(self.net.fetch("https://books.example/book")[1], b"book")
        self.assertEqual(self.calls, list(responses))

    def test_page_redirect_checks_new_hosts_robots(self):
        responses = {
            "https://books.example/robots.txt": httpx.Response(404),
            "https://books.example/book": httpx.Response(
                301, headers={"location": "https://other.example/book/42/"}),
            "https://other.example/robots.txt": httpx.Response(200, content=b"User-agent: *\nDisallow: /book/"),
        }
        self.transport(lambda req: responses[str(req.url)])
        with self.assertRaisesRegex(ValueError, "robots.txt 禁止访问"):
            self.net.fetch("https://books.example/book")
        self.assertEqual(self.calls, list(responses))

    def test_image_captcha_redirect_verifies_from_original_page(self):
        entry = "https://books.example/book/P29P.html"
        captcha = "https://books.example/WAF/VERIFY/CAPTCHA?info=temporary&from=%2Fbook%2FP29P.html"
        responses = {
            "https://books.example/robots.txt": httpx.Response(404),
            entry: httpx.Response(302, headers={"location": captcha}),
            captcha: httpx.Response(200, content=b"<title>Verify Yourself</title>"
                                    b"<form id='captcha-form'><input name='GOEDGE_WAF_CAPTCHA_CODE'></form>"),
        }
        self.transport(lambda req: responses[str(req.url)])
        with self.assertRaises(HumanVerification) as raised:
            Adapter().page(self.net, entry)
        self.assertEqual(raised.exception.url, entry)
        self.assertEqual(self.calls, list(responses))

    def test_robots_denial_does_not_open_page(self):
        self.transport(lambda req: httpx.Response(403))
        with self.assertRaises(httpx.HTTPStatusError):
            self.net.fetch("https://books.example/book")
        self.assertEqual(self.calls, ["https://books.example/robots.txt"])

    def test_robots_redirect_checks_destination_before_requesting(self):
        def resolve(host, port):
            ip = "127.0.0.1" if host == "127.0.0.1" else "93.184.215.14"
            return [(None, None, None, None, (ip, 0))]

        self.transport(lambda req: httpx.Response(
            302, headers={"location": "http://127.0.0.1/robots.txt"}))
        with patch("backend.crawler.network.socket.getaddrinfo", side_effect=resolve):
            with self.assertRaisesRegex(ValueError, "不允许访问本地"):
                self.net.fetch("https://books.example/book")
        self.assertEqual(self.calls, ["https://books.example/robots.txt"])
