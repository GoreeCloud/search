import json,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
from unit_tools import convert
from mcp_server import Session

class Units(unittest.TestCase):
    def test_exact(self):
        for expression,result in [("1 mi to km","1.609344"),("1 lb to g","453.59237"),("32 f to c","0"),("100 c to f","212"),("0 k to c","-273.15"),("1 gib to mib","1024"),("1 us_cup to ml","236.5882365")]:
            with self.subTest(expression=expression):
                r=convert(expression);self.assertEqual(r["result"],result);self.assertFalse(r["approximate"])
    def test_invalid(self):
        for expression in (None,True,"1 km to kg","-1 k to f","-500 f to c","1 usd to eur","1e9 m to km","1 constructor to m","1 m to km"+" "*90):
            self.assertIsNone(convert(expression))
    def test_approximation(self):
        r=convert("1 m to ft");self.assertEqual(r["result"],"3.280839895013");self.assertTrue(r["approximate"])
    def test_generated_table(self):
        self.assertEqual(Path("web/unit-definitions.js").read_text(),subprocess.check_output([sys.executable,"unit_tools.py"],text=True))
    @patch("mcp_server.query")
    def test_mcp_no_network(self,query):
        s=Session();s.negotiated=s.ready=True
        r=s.dispatch({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"convert_local","arguments":{"expression":"1 mi to km"}}})
        self.assertEqual(json.loads(r["result"]["content"][0]["text"])["result"],"1.609344")
        query.assert_not_called()
