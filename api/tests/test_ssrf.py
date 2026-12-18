"""SSRF guard gaps: IPv4 hidden in IPv6 (NAT64, v4-compatible) and DNS rebinding between check_url and connect."""
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

import main  # noqa: E402,F401  (sets sys.path for safe_fetch)
import safe_fetch  # noqa: E402


class EmbeddedV4Test(unittest.TestCase):
    def test_nat64_and_v4_compatible_private_targets_refused(self):
        for addr in ("64:ff9b::a9fe:a9fe", "64:ff9b::7f00:1", "64:ff9b::a00:1", "::7f00:1", "::ffff:169.254.169.254"):
            self.assertFalse(safe_fetch.public_ip(addr), addr)
            dns = mock.Mock(return_value=[(10, 1, 6, "", (addr, 80, 0, 0))])
            with mock.patch.object(safe_fetch.socket, "getaddrinfo", dns), self.assertRaises(safe_fetch.FetchError):
                safe_fetch.check_url("http://shop.example.com/")

    def test_public_targets_still_allowed(self):
        for addr in ("93.184.216.34", "64:ff9b::5db8:d822", "2606:4700::1111"):
            self.assertTrue(safe_fetch.public_ip(addr), addr)


class RebindingTest(unittest.TestCase):
    """check_url saw a public IP, but the connect lands on loopback (DNS answer changed): no request is sent."""

    def setUp(self):
        self.hits = []
        hits = self.hits

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<html>internal</html>")

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = "http://127.0.0.1:%d/admin" % self.server.server_port

    def test_rebound_connect_is_refused(self):
        with mock.patch.object(safe_fetch, "check_url"), self.assertRaises(safe_fetch.FetchError) as e:
            safe_fetch.get(self.url)
        self.assertEqual(e.exception.status, 502)
        self.assertEqual(self.hits, [])

    def test_other_requests_unaffected(self):
        self.assertEqual(requests.get(self.url, timeout=5).status_code, 200)


if __name__ == "__main__":
    unittest.main()
