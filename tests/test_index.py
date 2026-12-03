import json
import unittest
from index_cli import prepare
class Index(unittest.TestCase):
    def test_dedup(self):
        a={"url":"https://example.org","title":"Public","description":"Fixture","public":True}
        self.assertEqual(len(prepare(json.dumps([a,a]).encode())),1)
    def test_private_and_signed_urls(self):
        for url in ("https://127.0.0.1/a","https://10.0.0.1/a","https://host.local/a","https://example.org/?token=fixture"):
            with self.assertRaises(ValueError):prepare(json.dumps([{"url":url,"title":"x","description":"x","public":True}]).encode())
    def test_rejections(self):
        for a in [{"url":"https://example.org","title":"x","description":"x","public":False},
                  {"url":"file:///private","title":"x","description":"x","public":True},
                  {"url":"https://user:pass@example.org","title":"x","description":"x","public":True},
                  {"url":"https://example.org","title":"x","description":"x","public":True,"secret":"x"}]:
            with self.assertRaises(ValueError):prepare(json.dumps([a]).encode())


class InputSafety(unittest.TestCase):
    @unittest.skipUnless(hasattr(__import__("os"),"mkfifo"),"POSIX FIFO")
    def test_fifo_denied(self):
        import os,tempfile
        from pathlib import Path
        from index_cli import read_private
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fifo";os.mkfifo(p,0o600)
            with self.assertRaises(ValueError):read_private(p)
