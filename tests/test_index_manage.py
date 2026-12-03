import hashlib,json,unittest,urllib.error,io
from unittest.mock import patch,MagicMock
import index_manage as m
URL="https://example.org/public"
RECORD={"url":URL,"id":m.target(URL),"title":"Public","description":"Fixture"}
DIGEST=hashlib.sha256(m.canonical(RECORD)).hexdigest()
class Manage(unittest.TestCase):
    @patch("index_manage.request_json",return_value=RECORD)
    def test_inspect(self,req):
        r=m.inspect(URL,{})
        self.assertEqual(r["sha256"],DIGEST)
        self.assertTrue(req.call_args.args[0].endswith("/indexes/public_documents/documents/"+RECORD["id"]))
    @patch("index_manage.OPENER")
    @patch("index_manage.inspect",return_value={"id":RECORD["id"],"sha256":DIGEST})
    def test_revision_denied(self,inspect,opener):
        with self.assertRaises(ValueError):m.remove(URL,"0"*64,{})
        opener.open.assert_not_called()
    @patch("index_manage.request_json")
    def test_absence_exact(self,req):
        req.side_effect=urllib.error.HTTPError("http://fixture",404,"",{},io.BytesIO(b'{"code":"document_not_found"}'))
        self.assertIsNone(m.inspect(URL,{}))
        req.side_effect=urllib.error.HTTPError("http://fixture",404,"",{},io.BytesIO(b'{"code":"index_not_found"}'))
        with self.assertRaises(urllib.error.HTTPError):m.inspect(URL,{})
    @patch("index_manage.request_json",return_value={"status":"succeeded"})
    @patch("index_manage.OPENER")
    @patch("index_manage.inspect",side_effect=[{"id":RECORD["id"],"sha256":DIGEST},None])
    def test_remove_and_readback(self,inspect,opener,req):
        response=MagicMock();opener.open.return_value.__enter__.return_value=response
        response.read.return_value=b'{"taskUid":17}'
        self.assertEqual(m.remove(URL,DIGEST,{}),17)
        self.assertEqual(opener.open.call_args.args[0].get_method(),"DELETE")
        self.assertEqual(inspect.call_count,2)
    @patch.dict("os.environ",{"MEILI_MANAGE_KEY":"same","MEILI_SEARCH_KEY":"same"},clear=True)
    def test_key_reuse(self):
        with self.assertRaises(ValueError):m.credentials()
