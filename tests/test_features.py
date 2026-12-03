import unittest
from search_features import calculate,dedup_key,fuse,plain_text
class Features(unittest.TestCase):
    def test_calculator(self):
        self.assertEqual(calculate("0.1 + 0.2")["result"],"0.3")
        self.assertEqual(calculate("12 / 4")["result"],"3")
        for q in ("1/0","2**100","__import__('os')","2+3+4","1e9999 + 3","9"*81):
            self.assertIsNone(calculate(q))
    def test_tracking_dedup(self):
        self.assertEqual(dedup_key("https://example.org/a?utm_source=x&id=2#top"),"https://example.org/a?id=2#top")
        self.assertNotEqual(dedup_key("https://example.org/a?id=1"),dedup_key("https://example.org/a?id=2"))
    def test_preserve_distinct_destinations(self):
        self.assertNotEqual(dedup_key("https://example.org/#/a"),dedup_key("https://example.org/#/b"))
        self.assertEqual(dedup_key("https://example.org/?signature=x&utm_source=z"),"https://example.org/?signature=x&utm_source=z")
        self.assertEqual(dedup_key("https://example.org/?q=a%20b&utm_source=z&id=2"),"https://example.org/?q=a%20b&id=2")
        self.assertNotEqual(dedup_key("https://example.org/?id=1&id=2"),dedup_key("https://example.org/?id=2&id=1"))
    def test_fusion(self):
        a={"url":"https://example.org/a","source":"web"};b={"url":"https://example.org/b","source":"web"}
        c={"url":"https://example.org/b?utm_source=fixture","source":"library"}
        r=fuse({"web":[a,b],"library":[c]},["web","library"]);self.assertEqual([x["url"] for x in r],[b["url"],a["url"]]);self.assertEqual(r[0]["sources"],["web","library"]);self.assertEqual(r[0]["variants"]["library"],c);self.assertEqual(r[0]["variants"]["web"],b)
    def test_no_invisible_controls(self):
        self.assertEqual(plain_text("a\u202eb\x00c",10),"abc")
