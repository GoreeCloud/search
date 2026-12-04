import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from search import BoundedServer, Handler
from cli import query

class Fake(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        raw=self.rfile.read(int(self.headers["Content-Length"]))
        if self.path=="/search":
            assert b"format=json" in raw and b"safesearch=2" in raw
            data={"results":[{"title":"Web","url":"https://example.org","content":"External"}]}
        elif self.path=="/indexes/public_documents/search":
            assert self.headers["Authorization"]=="Bearer fixture-search-key"
            assert json.loads(raw)["attributesToRetrieve"]==["url","title","description"]
            data={"hits":[{"title":"Local","url":"https://example.net","description":"Library"}]}
        else:
            self.send_error(404);return
        b=json.dumps(data).encode()
        self.send_response(200);self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)

class HTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake=ThreadingHTTPServer(("127.0.0.1",0),Fake)
        cls.app=BoundedServer(("127.0.0.1",0),Handler)
        for s in (cls.fake,cls.app):
            threading.Thread(target=s.serve_forever,daemon=True).start()
        cls.url="http://127.0.0.1:"+str(cls.app.server_port)
        fake="http://127.0.0.1:"+str(cls.fake.server_port)
        cls.env=patch.dict(os.environ,{"SEARCH_URL":cls.url,"SEARCH_API_KEY":"fixture-api-key","SEARXNG_URL":fake,"MEILI_URL":fake,"MEILI_SEARCH_KEY":"fixture-search-key","SEARCH_ORIGIN":cls.url})
        cls.env.start()
    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        for s in (cls.app,cls.fake): s.shutdown();s.server_close()
    def test_cli_api_backends(self):
        r=query("fixture","all",confirm_upstream=True)
        self.assertEqual([i["title"] for i in r["results"]],["Web","Local"])
    def test_headers(self):
        with urllib.request.urlopen(self.url+"/") as r:
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            self.assertIn("default-src 'none'",r.headers["Content-Security-Policy"])
            self.assertIn(b"GoreeCloud Search",r.read())
    def test_unauthorized(self):
        req=urllib.request.Request(self.url+"/api/v1/search",data=b'{"q":"fixture"}',headers={"Content-Type":"application/json"})
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(req)
        self.assertEqual(e.exception.code,401)
    def test_cross_origin(self):
        req=urllib.request.Request(self.url+"/api/v1/search",data=b'{"q":"fixture"}',headers={"Content-Type":"application/json","Authorization":"Bearer fixture-api-key","Origin":"https://other.example"})
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(req)
        self.assertEqual(e.exception.code,403)
    def test_consent_missing(self):
        req=urllib.request.Request(self.url+"/api/v1/search",data=b'{"q":"fixture","scope":"web"}',headers={"Content-Type":"application/json","Authorization":"Bearer fixture-api-key"})
        with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(req)
        self.assertEqual(e.exception.code,400)
    def test_readiness_authenticated(self):
        from unittest.mock import patch
        with patch("search.readiness",return_value={"web":"denied","library":"reachable"}):
            req=urllib.request.Request(self.url+"/api/v1/readiness",headers={"Authorization":"Bearer fixture-api-key"})
            with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(req)
            self.assertEqual(e.exception.code,503)
            self.assertEqual(json.load(e.exception)["sources"]["web"],"denied")
        req=urllib.request.Request(self.url+"/api/v1/readiness")
        with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(req)
        self.assertEqual(e.exception.code,401)
    def test_health(self):
        with urllib.request.urlopen(self.url+"/healthz") as r:
            self.assertEqual(json.load(r)["status"],"alive")
