"""main.Hardening: security headers on every response and the request body cap."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)


class HardeningTest(unittest.TestCase):
    def test_security_headers(self):
        for r in (client.get("/v1/health"), client.get("/no-such-route"), client.post("/v1/extract", json={})):
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")
            self.assertEqual(r.headers["x-frame-options"], "DENY")
            self.assertEqual(r.headers["content-security-policy"], "frame-ancestors 'none'")
            self.assertEqual(r.headers["referrer-policy"], "strict-origin-when-cross-origin")

    def test_route_header_wins(self):
        r = client.get("/v1/share/" + "x" * 20)  # sets its own Referrer-Policy: no-referrer
        self.assertEqual(r.headers.get_list("referrer-policy"), ["no-referrer"])

    def test_body_cap(self):
        r = client.post("/v1/extract", content=b"{}", headers={"Content-Type": "application/json",
                                                              "Content-Length": str(main.MAX_BODY + 1)})
        self.assertEqual(r.status_code, 413)
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        r = client.post("/v1/extract", content=iter([b"{}"]), headers={"Content-Type": "application/json"})  # chunked
        self.assertEqual(r.status_code, 411)
        self.assertEqual(client.post("/v1/extract", json={"text": "Blue tee"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
