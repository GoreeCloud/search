import json
import subprocess
import sys
import unittest
from unittest.mock import patch
from mcp_server import Session

class Protocol(unittest.TestCase):
    def request(self, s, method, params=None, rid=1):
        return s.dispatch({"jsonrpc":"2.0","id":rid,"method":method,"params":params or {}})
    def ready(self):
        s=Session()
        self.assertEqual(self.request(s,"initialize",{"protocolVersion":"2025-06-18"})["result"]["protocolVersion"],"2025-06-18")
        self.assertIsNone(s.dispatch({"jsonrpc":"2.0","method":"notifications/initialized"}))
        return s
    def test_init_required(self):
        self.assertEqual(self.request(Session(),"tools/list")["error"]["code"],-32002)
    @patch("mcp_server.query")
    def test_consent_and_local(self,q):
        s=self.ready()
        r=self.request(s,"tools/call",{"name":"search_web","arguments":{"q":"test","scope":"web"}})
        self.assertTrue(r["result"]["isError"]);q.assert_not_called()
        q.return_value={"results":[],"sources":{"library":"ok"}}
        r=self.request(s,"tools/call",{"name":"search_web","arguments":{"q":"test"}})
        self.assertFalse(r["result"]["isError"]);q.assert_called_once_with("test","library",2,1,False)
    @patch("mcp_server.query")
    def test_language_forwarding(self,q):
        s=self.ready();q.return_value={"results":[]}
        r=self.request(s,"tools/call",{"name":"search_web","arguments":{"q":"test","scope":"web","confirm_upstream":True,"language":"fr-CA"}})
        self.assertFalse(r["result"]["isError"])
        q.assert_called_once_with("test","web",2,1,True,language="fr-CA")
    def test_list_and_unknown(self):
        s=self.ready()
        self.assertEqual(self.request(s,"tools/list")["result"]["tools"][0]["name"],"search_web")
        self.assertEqual(self.request(s,"tools/call",{"name":"delete"})["error"]["code"],-32602)
    @patch("mcp_server.query")
    def test_calculate_local(self,query):
        s=self.ready()
        r=self.request(s,"tools/call",{"name":"calculate_local","arguments":{"expression":"0.1 + 0.2"}})
        self.assertFalse(r["result"]["isError"])
        self.assertEqual(json.loads(r["result"]["content"][0]["text"])["result"],"0.3")
        for expression in ("1/0","__import__('os')",True):
            r=self.request(s,"tools/call",{"name":"calculate_local","arguments":{"expression":expression}})
            self.assertTrue(r["result"]["isError"])
        query.assert_not_called()
    def test_stdio(self):
        lines=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05"}},
               {"jsonrpc":"2.0","method":"notifications/initialized"},
               {"jsonrpc":"2.0","id":2,"method":"tools/list"}]
        r=subprocess.run([sys.executable,"mcp_server.py"],input="".join(json.dumps(i)+"\n" for i in lines),text=True,capture_output=True,timeout=5,check=True)
        a=[json.loads(l) for l in r.stdout.splitlines()]
        self.assertEqual([i["id"] for i in a],[1,2]);self.assertFalse(r.stderr)
