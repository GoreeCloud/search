"""Process lifecycle tests; loopback only, no live backends."""
import os
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import unittest
import urllib.request

ROOT=Path(__file__).resolve().parent.parent

class Shutdown(unittest.TestCase):
    def test_idle_sigterm_and_sigint_exit_cleanly(self):
        for sig in (signal.SIGTERM,signal.SIGINT):
            with self.subTest(signal=sig):
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1",0))
                    port=sock.getsockname()[1]
                env=os.environ.copy()
                for name in list(env):
                    if name.startswith(("SEARCH_","SEARXNG_","MEILI_","IDENTITY_")):
                        env.pop(name)
                env["SEARXNG_URL"]="http://127.0.0.1:9"
                process=subprocess.Popen([sys.executable,"-B",str(ROOT/"search.py"),"--port",str(port)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                try:
                    for _ in range(60):
                        if process.poll() is not None:self.fail("server exited before health")
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz",timeout=.5) as r:
                                if r.status==200:break
                        except OSError:pass
                        time.sleep(.05)
                    else:self.fail("server not ready")
                    process.send_signal(sig)
                    self.assertEqual(process.wait(timeout=5),0)
                finally:
                    if process.poll() is None:
                        process.kill();process.wait(timeout=5)

    def test_active_request_drains_before_exit(self):
        entered=threading.Event()
        release=threading.Event()
        class Fixture(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                entered.set()
                if not release.wait(4):return
                body=b'{"hits":[{"url":"https://example.org/fixture","title":"Synthetic shutdown fixture"}]}'
                self.send_response(200)
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        upstream=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
        worker=threading.Thread(target=upstream.serve_forever,daemon=True)
        worker.start()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        env={k:v for k,v in os.environ.items() if not k.startswith(("SEARCH_","MEILI_","SEARXNG_","IDENTITY_"))}
        env.update(SEARXNG_URL="http://127.0.0.1:9",MEILI_URL=f"http://127.0.0.1:{upstream.server_port}",MEILI_SEARCH_KEY="synthetic-shutdown-key")
        process=subprocess.Popen([sys.executable,"-B",str(ROOT/"search.py"),"--port",str(port)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        base=f"http://127.0.0.1:{port}"
        outcome=[]
        def request():
            try:
                req=urllib.request.Request(base+"/api/v1/search",data=b'{"q":"fixture","scope":"library"}',headers={"Content-Type":"application/json"})
                with urllib.request.urlopen(req,timeout=8) as response:
                    outcome.append((response.status,json.load(response)))
            except Exception as exc:outcome.append(exc)
        client=threading.Thread(target=request,daemon=True)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(base+"/healthz",timeout=.5):break
                except OSError:time.sleep(.05)
            else:self.fail("no health")
            client.start()
            self.assertTrue(entered.wait(3))
            process.send_signal(signal.SIGTERM)
            time.sleep(.4)
            self.assertIsNone(process.poll())
            release.set()
            self.assertEqual(process.wait(timeout=5),0)
            client.join(timeout=5)
            self.assertEqual(len(outcome),1)
            self.assertIsInstance(outcome[0],tuple)
            status,data=outcome[0]
            self.assertEqual(status,200)
            self.assertEqual(data["results"][0]["title"],"Synthetic shutdown fixture")
            self.assertEqual(data["sources"],{"library":"ok"})
        finally:
            release.set()
            if process.poll() is None:process.kill();process.wait(timeout=5)
            upstream.shutdown();upstream.server_close();worker.join(timeout=5)

if __name__=="__main__":unittest.main()
