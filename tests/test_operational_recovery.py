"""Synthetic HTTPS rollover and independent backend recovery; no live services."""
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import search

class Backend(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def reply(self, code, value):
        body=json.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        self.reply(200,{"status":"ok"}) if self.path=="/healthz" else self.reply(404,{})
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path=="/search":
            self.reply(503,{}) if self.server.offline else self.reply(200,{"results":[{"url":"https://example.org/web","title":"Web fixture"}]})
        elif self.path=="/indexes/public_documents/search":
            self.reply(503,{}) if self.server.offline else self.reply(200,{"hits":[{"url":"https://example.org/library","title":"Library fixture"}]})
        else:self.reply(404,{})

@contextmanager
def backend(cert=None,key=None):
    s=ThreadingHTTPServer(("127.0.0.1",0),Backend)
    s.offline=False
    if cert:
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert,key)
        s.socket=context.wrap_socket(s.socket,server_side=True)
    t=threading.Thread(target=s.serve_forever,daemon=True)
    t.start()
    try:yield s
    finally:s.shutdown();s.server_close();t.join(timeout=5)

def request(base,scope="all",consent=True):
    req=urllib.request.Request(base+"/api/v1/search",data=json.dumps({"q":"synthetic fixture","scope":scope,"confirm_upstream":consent}).encode(),headers={"Authorization":"Bearer synthetic-preview-fixture","Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=10) as r:return r.status,json.load(r)
    except urllib.error.HTTPError as e:
        with e:return e.code,json.load(e)

class Recovery(unittest.TestCase):
    def test_independent_outage_and_recovery(self):
        with backend() as web,backend() as lib:
            app=search.BoundedServer(("127.0.0.1",0),search.Handler)
            t=threading.Thread(target=app.serve_forever,daemon=True);t.start()
            try:
                base=f"http://127.0.0.1:{app.server_port}"
                env={"SEARCH_API_KEY":"synthetic-preview-fixture","SEARXNG_URL":f"http://127.0.0.1:{web.server_port}","MEILI_URL":f"http://127.0.0.1:{lib.server_port}","MEILI_SEARCH_KEY":"synthetic-library-fixture"}
                with patch.dict(os.environ,env,clear=True):
                    for a,b,status,states in [
                        (False,False,200,{"web":"ok","library":"ok"}),
                        (True,False,200,{"web":"unavailable","library":"ok"}),
                        (False,True,200,{"web":"ok","library":"unavailable"}),
                        (True,True,503,{"web":"unavailable","library":"unavailable"}),
                        (False,False,200,{"web":"ok","library":"ok"})]:
                        web.offline=a;lib.offline=b
                        code,result=request(base)
                        self.assertEqual((code,result["sources"]),(status,states))
                        self.assertEqual(len(result["results"]),2-int(a)-int(b))
                    self.assertEqual(request(base,"web",False)[0],400)
            finally:app.shutdown();app.server_close();t.join(timeout=5)

    @unittest.skipUnless(shutil.which("openssl"),"OpenSSL required")
    def test_scoped_ca_rollover(self):
        with tempfile.TemporaryDirectory(prefix="gc-search-rollover-") as tmp:
            root=Path(tmp)
            def openssl(*args):
                subprocess.run(["openssl",*map(str,args)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            def issue(name):
                ca=root/(name+"-ca.pem");cakey=root/(name+"-ca.key")
                leaf=root/(name+".pem");key=root/(name+".key");csr=root/(name+".csr")
                openssl("req","-x509","-newkey","rsa:2048","-nodes","-days","2","-subj","/CN=Search fixture "+name,"-addext","basicConstraints=critical,CA:TRUE","-addext","keyUsage=critical,keyCertSign,cRLSign","-keyout",cakey,"-out",ca)
                openssl("req","-new","-newkey","rsa:2048","-nodes","-subj","/CN=localhost","-keyout",key,"-out",csr)
                ext=root/(name+".ext");ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n")
                openssl("x509","-req","-in",csr,"-CA",ca,"-CAkey",cakey,"-CAcreateserial","-days","1","-extfile",ext,"-out",leaf)
                return ca,leaf,key
            old,old_leaf,old_key=issue("old")
            new,new_leaf,new_key=issue("new")
            overlap=root/"overlap.pem";overlap.write_bytes(old.read_bytes()+new.read_bytes())
            with backend(old_leaf,old_key) as a,backend(new_leaf,new_key) as b:
                def probe(server,cafile,host="localhost"):
                    ctx=ssl.create_default_context(cafile=str(cafile))
                    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),search.NoRedirect(),urllib.request.HTTPSHandler(context=ctx))
                    with patch.dict(os.environ,{"SEARXNG_URL":f"https://{host}:{server.server_port}","SEARXNG_SERVICE_TOKEN":"synthetic-search-route-fixture-00001"},clear=True),patch("search.OPENER",opener):
                        return search.web_readiness()
                self.assertEqual(probe(a,old),"reachable")
                self.assertEqual(probe(b,old),"unavailable")
                self.assertEqual(probe(a,overlap),"reachable")
                self.assertEqual(probe(b,overlap),"reachable")
                self.assertEqual(probe(b,new),"reachable")
                self.assertEqual(probe(a,new),"unavailable")
                self.assertEqual(probe(b,new,"127.0.0.1"),"unavailable")
                self.assertEqual(probe(a,overlap),"reachable") # rollback with both anchors
                self.assertEqual(probe(a,old),"reachable") # retire new fixture
