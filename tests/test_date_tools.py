import json,unittest
from unittest.mock import patch
from date_tools import date_calculate
from mcp_server import Session
class Dates(unittest.TestCase):
    def test_calendar(self):
        for expression,result in [("2024-02-28 + 1 day","2024-02-29"),("2025-02-28 + 1 day","2025-03-01"),("2026-01-01 - 1 day","2025-12-31"),("days between 2024-02-28 and 2024-03-01","2"),("days between 2024-03-01 and 2024-02-28","-2"),("0001-01-01 + 1 day","0001-01-02")]:
            self.assertEqual(date_calculate(expression)["result"],result)
    def test_invalid(self):
        for expression in (None,True,"2025-02-29 + 1 day","0000-01-01 + 1 day","9999-12-31 + 1 day","0001-01-01 - 1 day","2026-01-01 + 36601 days","today + 1 day"):
            self.assertIsNone(date_calculate(expression))
    @patch("mcp_server.query")
    def test_mcp(self,query):
        s=Session();s.negotiated=s.ready=True
        r=s.dispatch({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"date_local","arguments":{"expression":"2024-02-28 + 1 day"}}})
        self.assertEqual(json.loads(r["result"]["content"][0]["text"])["result"],"2024-02-29")
        query.assert_not_called()
