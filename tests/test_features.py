import unittest
from search_features import calculate,dedup_key,fuse,plain_text
class Features(unittest.TestCase):
    def test_calculator(self):
        self.assertEqual(calculate("0.1 + 0.2")["result"],"0.3")
        self.assertEqual(calculate("12 / 4")["result"],"3")
        for q in ("1/0","2**100","__import__('os')","2+3+4","1e9999 + 3","9"*81):
            self.assertIsNone(calculate(q))
    def test_calculator_bounds_and_parity(self):
        for expression,expected,approx in [
            ("999999999999.99999999 * 999999999999.99999999","999999999999999999980000.0000000000000001",False),
            ("-0.00000001 / 999999999999","0",True),
            ("1 / 3","0.3333333333333333",True),
            ("-1 / 8","-0.125",False)]:
            r=calculate(expression)
            self.assertEqual((r["result"],r["approximate"]),(expected,approx))
        for expression in ("١ + ٢","1 + 2\n","1 + 2\u00a0",None):
            self.assertIsNone(calculate(expression))
    def test_percentage(self):
        for expression,result in [("15% of 240","36"),("0.1% of 0.2","0.0002"),("-5 % OF 20","-1"),("100% of 0","0")]:
            self.assertEqual(calculate(expression)["result"],result)
        for expression in ("1% of 2 + 3","1% of 2\n","1% of 1e9","1% of 9999999999999"):
            self.assertIsNone(calculate(expression))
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
