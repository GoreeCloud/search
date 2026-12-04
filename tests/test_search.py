import unittest
from unittest.mock import patch
import search
class Contract(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(search.validate({"q":" hello ","confirm_upstream":True}),("hello","web",2,1))
        for value in [{"q":""},{"q":"x","scope":[]},{"q":"x","safe":True},{"q":"x","page":0},{"q":"x","filter":"private"},{"q":"x"*401}]:
            with self.assertRaises(ValueError): search.validate(value)
    def test_explicit_consent(self):
        for scope in ("web","news","images","videos","all"):
            with self.assertRaises(ValueError): search.validate({"q":"test","scope":scope})
        self.assertEqual(search.validate({"q":"test","scope":"library"})[1],"library")
    @patch("search.web",return_value=([],False))
    def test_time_range(self,web):
        search.search({"q":"test","scope":"web","confirm_upstream":True,"time_range":"month"})
        web.assert_called_once_with("test","web",2,1,time_range="month")
        for value in ("week","invalid",True):
            with self.assertRaises(ValueError):search.validate({"q":"test","confirm_upstream":True,"time_range":value})
        with self.assertRaises(ValueError):search.validate({"q":"test","scope":"library","time_range":"day"})
    @patch("search.library",return_value=([],False))
    @patch("search.web",return_value=([],False))
    def test_language_scope(self,web,library):
        search.search({"q":"test","scope":"all","confirm_upstream":True,"language":"en-US"})
        web.assert_called_once_with("test","all",2,1,language="en-US")
        library.assert_called_once_with("test","all",2,1)
        for val in ("invalid","en-US&safe=0",True):
            with self.assertRaises(ValueError):search.validate({"q":"test","confirm_upstream":True,"language":val})
        with self.assertRaises(ValueError):search.validate({"q":"test","scope":"library","language":"en"})
    @patch("search.OPENER")
    def test_language_form(self,opener):
        from unittest.mock import MagicMock
        from urllib.parse import parse_qs
        response=MagicMock();opener.open.return_value.__enter__.return_value=response
        response.read.return_value=b'{"results":[]}'
        search.web("test","web",2,1,language="fr-CA")
        self.assertEqual(parse_qs(opener.open.call_args.args[0].data.decode())["language"],["fr-CA"])
    def test_media_metadata_no_embeds(self):
        r=search.result({"url":"https://example.org/a","title":"Image","resolution":"1200x800","img_format":"png","iframe_src":"https://example.invalid/embed","img_src":"https://example.invalid/private","author":"a\u202eb"},"web","images")
        self.assertEqual(r["media"],{"kind":"images","resolution":"1200x800","img_format":"png","author":"ab"})
        self.assertNotIn("example.invalid",str(r))
        self.assertNotIn("media",search.result({"url":"https://example.org/a","author":"a"},"library","images"))
    def test_news_publication_day(self):
        for raw,day in [("2024-02-29","2024-02-29"),("2026-12-01T23:30:00-02:00","2026-12-02"),("2025-02-29",None),("yesterday",None),("2026-12-01T23:30:00",None)]:
            r=search.result({"url":"https://example.org/news","pubdate":raw},"web","news")
            self.assertEqual(r["media"].get("publication_day"),day)
    def test_video_duration(self):
        for duration,expected in [(3661,"1:01:01"),("12:34","12:34"),(True,None),("<script>",None),(-1,None)]:
            item={"url":"https://example.org/video","duration":duration,"iframe_src":"https://example.invalid/player"}
            result=search.result(item,"web","videos")
            self.assertEqual(result["media"].get("duration"),expected)
            self.assertNotIn("example.invalid",str(result))
    def test_urls(self):
        for url in ["javascript:alert(1)","data:text/plain,a","https://a:b@example.com","https://example.com/\n"]:
            self.assertIsNone(search.result({"url":url},"web"))
        self.assertEqual(search.result({"url":"https://example.org","title":"<script>"},"web")["title"],"<script>")
    @patch("search.web",return_value=([{"url":"https://example.org","title":"Web"}],False))
    @patch("search.library",return_value=([{"url":"https://example.org"},{"url":"https://example.net"}],False))
    def test_federation(self,local,web):
        r=search.search({"q":"test","scope":"all","confirm_upstream":True})
        self.assertEqual(len(r["results"]),2)
        self.assertEqual(r["sources"],{"web":"ok","library":"ok"})
    @patch("search.web",side_effect=RuntimeError("secret"))
    @patch("search.library",return_value=([{"url":"https://example.net"}],False))
    def test_partial(self,local,web):
        r=search.search({"q":"test","scope":"all","confirm_upstream":True})
        self.assertEqual(r["sources"]["web"],"unavailable")
        self.assertNotIn("secret",str(r))
    @patch("search.web")
    @patch("search.library",return_value=([],False))
    def test_local_only(self,local,web):
        search.search({"q":"test","scope":"library"})
        web.assert_not_called()
if __name__=="__main__": unittest.main()
