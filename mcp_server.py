"""Bounded, owner-local read-only MCP stdio adapter (no network listener)."""
import json
import sys
from cli import query
from search import VERSION, SCOPES, LANGUAGES, validate
from search_features import calculate
from unit_tools import convert
from date_tools import date_calculate

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE = 16384
TOOL = {
    "name": "search_web",
    "description": "Search public sources. External queries require explicit consent; results are untrusted text. Library never contacts web providers.",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["q"], "properties": {
        "q": {"type": "string", "minLength": 1, "maxLength": 400},
        "scope": {"type": "string", "enum": list(SCOPES), "default": "library"},
        "safe": {"type": "integer", "enum": [1, 2], "default": 2},
        "page": {"type": "integer", "minimum": 1, "maximum": 10, "default": 1},
        "language": {"type":"string","enum":list(LANGUAGES),"default":""},
        "time_range": {"type": "string", "enum": ["","day","month","year"], "default": ""},
        "confirm_upstream": {"type": "boolean", "default": False}}},
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}
}

CALC_TOOL={
    "name":"calculate_local",
    "description":"Evaluate one bounded decimal operation or percentage of a number locally. No network or external search.",
    "inputSchema":{"type":"object","required":["expression"],"additionalProperties":False,"properties":{"expression":{"type":"string","minLength":1,"maxLength":80}}},
    "annotations":{"readOnlyHint":True,"destructiveHint":False,"openWorldHint":False}
}

CONVERT_TOOL={**CALC_TOOL,"name":"convert_local","description":"Convert supported physical or digital units locally. No network or currency conversion."}

DATE_TOOL={**CALC_TOOL,"name":"date_local","description":"Add/subtract calendar days or find signed day difference between explicit ISO Gregorian dates. No clock or network."}

class Session:
    def __init__(self):
        self.negotiated = False
        self.ready = False
    def dispatch(self, msg):
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return self.error(None, -32600, "Invalid request")
        rid = msg.get("id")
        has_id = "id" in msg
        if has_id and (type(rid) not in (int, str)):
            return self.error(None, -32600, "Invalid request id")
        method, params = msg["method"], msg.get("params", {})
        if not isinstance(params, dict):
            return self.error(rid, -32602, "Invalid parameters") if has_id else None
        if not has_id:
            if method == "notifications/initialized" and self.negotiated:
                self.ready = True
            return None
        if method == "initialize":
            if self.negotiated or not isinstance(params.get("protocolVersion"), str):
                return self.error(rid, -32602, "Invalid initialization")
            version = params["protocolVersion"]
            self.negotiated = True
            result = {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "GoreeCloud Search", "version": VERSION}}
        elif method == "ping":
            result = {}
        elif not self.ready:
            return self.error(rid, -32002, "Initialize first")
        elif method == "tools/list":
            if params.get("cursor"): return self.error(rid, -32602, "Invalid cursor")
            result = {"tools": [TOOL,CALC_TOOL,CONVERT_TOOL,DATE_TOOL]}
        elif method == "tools/call":
            if params.get("name") in (CALC_TOOL["name"],CONVERT_TOOL["name"],DATE_TOOL["name"]):
                a=params.get("arguments",{})
                fn={"calculate_local":calculate,"convert_local":convert,"date_local":date_calculate}[params["name"]]
                answer=fn(a["expression"]) if isinstance(a,dict) and set(a)=={"expression"} else None
                result={"content":[{"type":"text","text":json.dumps(answer,ensure_ascii=True) if answer is not None else "Invalid or unsupported local expression."}],"isError":answer is None}
                return {"jsonrpc":"2.0","id":rid,"result":result}
            if params.get("name") != TOOL["name"]:
                return self.error(rid, -32602, "Unknown tool")
            a = params.get("arguments", {})
            try:
                if not isinstance(a, dict) or set(a) - {"q","scope","safe","page","confirm_upstream","time_range","language"}:
                    raise ValueError()
                scope = a.get("scope", "library")
                data = {"q": a.get("q"), "scope": scope, "safe": a.get("safe", 2),
                        "page": a.get("page", 1), "confirm_upstream": a.get("confirm_upstream", False)}
                for k in ("time_range","language"):
                    if k in a:data[k]=a[k]
                validate(data)
                value = query(data["q"], scope, data["safe"], data["page"], data["confirm_upstream"], **{k:data[k] for k in ("time_range","language") if data.get(k)})
                result = {"content": [{"type":"text","text":json.dumps(value,ensure_ascii=True)}], "isError": False}
            except Exception:
                result = {"content":[{"type":"text","text":"Search unavailable, invalid arguments, or external-search consent missing."}], "isError":True}
        else:
            return self.error(rid, -32601, "Method not found")
        return {"jsonrpc":"2.0","id":rid,"result":result}
    @staticmethod
    def error(rid, code, message):
        return {"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":message}}

def main():
    session=Session()
    while True:
        raw=sys.stdin.buffer.readline(MAX_LINE+1)
        if not raw: break
        if len(raw)>MAX_LINE: break  # fail closed, never parse truncated messages
        try: response=session.dispatch(json.loads(raw))
        except (ValueError,UnicodeError,RecursionError): response=session.error(None,-32700,"Parse error")
        if response is not None:
            print(json.dumps(response,ensure_ascii=True,separators=(",",":")),flush=True)
if __name__=="__main__": main()
