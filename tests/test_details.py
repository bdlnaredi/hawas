import http.server, os, sys, threading, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import details as d
H32, TOK = "0123456789abcdef" * 2, "eyJhbGciOi.eyJhdWQi-_x." + "a" * 43
d.time.sleep = lambda s: None
class T(unittest.TestCase):
    def test_key(self):
        for raw, want in ((f" {H32}\n", H32), (f'"{H32}"', H32), (f"Bearer {TOK}", TOK), ("\u200b" + TOK[:30] + " " + TOK[30:], TOK), (f"Authorization: Bearer {TOK}", TOK)):
            self.assertEqual(d.clean_key(raw), want)
        for bad in ("abc", TOK[:20] + "…", "ह" * 32):
            with self.assertRaisesRegex(d.LookupFailed, "doesn't look like"):
                d.clean_key(bad)
    def test_reasons_and_retry(self):
        hits = []
        class S(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                hits.append(1)
                if len(hits) < 3: return self.connection.close()
                self.send_response(401 if "bad" in self.path else 200); self.end_headers(); self.wfile.write(b"{}")
        s = http.server.HTTPServer(("127.0.0.1", 0), S); threading.Thread(target=s.serve_forever, daemon=True).start()
        d.API = f"http://127.0.0.1:{s.server_port}"
        self.assertEqual(d.call(H32, "/x"), {}); self.assertEqual(len(hits), 3)
        with self.assertRaisesRegex(d.LookupFailed, "didn't accept"): d.call(H32, "/bad")
        s.shutdown(); s.server_close()
        with self.assertRaisesRegex(d.LookupFailed, "connection was cut"): d.call(H32, "/x")
        d.API = "http://nope.invalid"
        with self.assertRaisesRegex(d.LookupFailed, "DNS"): d.call(H32, "/x")
unittest.main()
