"""Real HTTPS transport tests; private temporary CA, no live issuer or external network."""
import json, os, shutil, ssl, subprocess, tempfile, threading, time, unittest
import urllib.parse, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import machine_identity as identity
from cli import api_target

@unittest.skipUnless(shutil.which("openssl"),"OpenSSL required for isolated TLS fixture")
class Transport(unittest.TestCase):
    def test_tls_and_revocation(self):
        with tempfile.TemporaryDirectory(prefix="gc-search-tls-") as tmp:
            root=Path(tmp); cert=root/"cert.pem"; key=root/"key.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost","-keyout",str(key),"-out",str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            state={"count":0,"mode":"active"}
            class Issuer(BaseHTTPRequestHandler):
                def log_message(self,*args):pass
                def do_POST(self):
                    state["count"]+=1
                    if self.path!="/application/o/introspect/":
                        self.send_error(404);return
                    assert self.headers["Authorization"].startswith("Basic ")
                    body=urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                    assert body=={"token":["synthetic-access-token-fixture"],"token_type_hint":["access_token"]}
                    if state["mode"]=="redirect":
                        self.send_response(307);self.send_header("Location","/unexpected");self.end_headers();return
                    if state["mode"]=="duplicate":
                        raw=b'{"active":false,"active":true}'
                    else:
                        raw=json.dumps({"active":state["mode"]=="active","iss":state["issuer"],"aud":"fixture","sub":"service","client_id":"caller","exp":int(time.time())+60,"scope":"search.library"}).encode()
                    self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
            server=ThreadingHTTPServer(("127.0.0.1",0),Issuer)
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key)
            server.socket=context.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f"https://localhost:{server.server_port}"
            state["issuer"]=origin+"/application/o/search/"
            env={"IDENTITY_INTROSPECTION_URL":origin+"/application/o/introspect/","IDENTITY_ISSUER":state["issuer"],"IDENTITY_AUDIENCE":"fixture","IDENTITY_INTROSPECTION_CLIENT":"resource","IDENTITY_INTROSPECTION_SECRET":"synthetic-introspection-secret-fixture","IDENTITY_ALLOWED_SUBJECT":"service","IDENTITY_ALLOWED_CLIENT":"caller"}
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),identity.NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(cert))))
            token="Bearer synthetic-access-token-fixture"
            try:
                with patch.dict(os.environ,env,clear=True):
                    # Default system trust must reject the temporary fixture certificate.
                    with self.assertRaises(identity.Unavailable):identity.inspect_token(token)
                    self.assertEqual(state["count"],0)
                    with patch("machine_identity.OPENER",opener):
                        self.assertEqual(identity.inspect_token(token),{"search.library"})
                        state["mode"]="revoked"
                        with self.assertRaises(identity.Denied):identity.inspect_token(token)
                        state["mode"]="duplicate"
                        with self.assertRaises(identity.Unavailable):identity.inspect_token(token)
                        state["mode"]="redirect"
                        with self.assertRaises(identity.Unavailable):identity.inspect_token(token)
                        self.assertEqual(state["count"],4)
            finally:server.shutdown();server.server_close();thread.join(timeout=5)
    def test_distinct_cli_access_token(self):
        with patch.dict(os.environ,{"SEARCH_URL":"https://search.example.invalid","SEARCH_ACCESS_TOKEN":"synthetic-access-token-fixture"},clear=True):
            self.assertEqual(api_target(),("https://search.example.invalid",{"Authorization":"Bearer synthetic-access-token-fixture"}))
            with patch.dict(os.environ,{"SEARCH_API_KEY":"preview"}):
                with self.assertRaises(ValueError):api_target()
        with patch.dict(os.environ,{"SEARCH_URL":"http://search.example.invalid","SEARCH_ACCESS_TOKEN":"synthetic-access-token-fixture"},clear=True):
            with self.assertRaises(ValueError):api_target()
