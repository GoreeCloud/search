import json,time,unittest,threading,urllib.request,urllib.error
from unittest.mock import patch,MagicMock
import machine_identity as identity
import search
ENV={"IDENTITY_INTROSPECTION_URL":"https://identity.example.invalid/application/o/introspect/","IDENTITY_ISSUER":"https://identity.example.invalid/application/o/search/","IDENTITY_AUDIENCE":"search-fixture","IDENTITY_INTROSPECTION_CLIENT":"resource-fixture","IDENTITY_INTROSPECTION_SECRET":"synthetic-introspection-secret-fixture","IDENTITY_ALLOWED_SUBJECT":"service-subject-fixture","IDENTITY_ALLOWED_CLIENT":"caller-fixture","SEARCH_AUTH_MODE":"machine"}
TOKEN="Bearer synthetic-access-token-fixture"
def claims():
    return {"active":True,"iss":ENV["IDENTITY_ISSUER"],"aud":ENV["IDENTITY_AUDIENCE"],"sub":ENV["IDENTITY_ALLOWED_SUBJECT"],"client_id":ENV["IDENTITY_ALLOWED_CLIENT"],"exp":int(time.time())+60,"scope":"search.library search.health"}
class Admission(unittest.TestCase):
    @patch.dict("os.environ",ENV,clear=True)
    @patch("machine_identity.OPENER")
    def test_introspection_and_revocation(self,opener):
        response=MagicMock();opener.open.return_value.__enter__.return_value=response
        response.read.return_value=json.dumps(claims()).encode()
        self.assertEqual(identity.inspect_token(TOKEN),{"search.library","search.health"})
        self.assertEqual(opener.open.call_args.args[0].full_url,ENV["IDENTITY_INTROSPECTION_URL"])
        self.assertNotIn("synthetic-access-token",opener.open.call_args.args[0].full_url)
        for override in ({"active":False},{"active":"true"},{"iss":"wrong"},{"aud":["search-fixture","other"]},{"sub":"wrong"},{"client_id":"wrong"},{"exp":0},{"exp":True},{"nbf":int(time.time())+600},{"scope":"other"},{"token_type":"refresh_token"}):
            response.read.return_value=json.dumps(claims()|override).encode()
            with self.assertRaises(identity.Denied):identity.inspect_token(TOKEN)
        opener.open.side_effect=OSError()
        with self.assertRaises(identity.Unavailable):identity.inspect_token(TOKEN)
    @patch.dict("os.environ",ENV|{"IDENTITY_INTROSPECTION_URL":"http://identity.example.invalid/application/o/introspect/"},clear=True)
    @patch("machine_identity.OPENER")
    def test_plaintext_denial(self,opener):
        with self.assertRaises(identity.Unavailable):identity.inspect_token(TOKEN)
        opener.open.assert_not_called()
    @patch.dict("os.environ",ENV,clear=True)
    @patch("search.machine_identity.inspect_token",return_value={"search.library"})
    @patch("search.search",return_value={"results":[],"sources":{"library":"ok"},"page":1})
    def test_http_scope_fence(self,backend,inspect):
        s=search.BoundedServer(("127.0.0.1",0),search.Handler)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        try:
            base=f"http://127.0.0.1:{s.server_port}"
            def call(scope,token=TOKEN):
                req=urllib.request.Request(base+"/api/v1/search",data=json.dumps({"q":"fixture","scope":scope,"confirm_upstream":True}).encode(),headers={"Authorization":token,"Content-Type":"application/json"})
                try:
                    with urllib.request.urlopen(req,timeout=5) as r:return r.status
                except urllib.error.HTTPError as e:return e.code
            with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(base+"/")
            self.assertEqual(e.exception.code,404)
            self.assertEqual(call("web"),403)
            self.assertEqual(call("all"),403)
            backend.assert_not_called()
            self.assertEqual(call("library"),200)
            backend.assert_called_once()
            inspect.side_effect=identity.Denied()
            self.assertEqual(call("library"),401)
            inspect.side_effect=identity.Unavailable()
            self.assertEqual(call("library"),503)
            self.assertEqual(backend.call_count,1)
        finally:s.shutdown();s.server_close();t.join(timeout=5)
