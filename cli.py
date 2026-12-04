"""Owner or Mesh client; the query is sent only to the configured GoreeCloud API."""
import argparse, getpass, json, os, sys, urllib.parse
from search import endpoint, request_json, validate, VERSION, LANGUAGES
from search_features import calculate
from unit_tools import convert
from date_tools import date_calculate
import urllib.error
def api_target():
    preview=os.environ.get("SEARCH_API_KEY","")
    access=os.environ.get("SEARCH_ACCESS_TOKEN","")
    if preview and access:raise ValueError("preview key and machine access token are mutually exclusive")
    key=access or preview
    if key and (len(key)>8192 or any(not 33<=ord(c)<=126 for c in key)):raise ValueError("invalid credential format")
    base=endpoint("SEARCH_URL","http://127.0.0.1:8787")
    target=urllib.parse.urlsplit(base)
    if target.scheme!="https" and target.hostname not in ("127.0.0.1","localhost","::1"):
        raise ValueError("TLS required for remote API")
    return base,{"Authorization":"Bearer "+key} if key else {}

def query(q, scope="web", safe=2, page=1, confirm_upstream=False, time_range="", language=""):
    data={"q":q,"scope":scope,"safe":safe,"page":page,"confirm_upstream":confirm_upstream}
    if time_range:data["time_range"]=time_range
    if language:data["language"]=language
    validate(data)
    base,auth=api_target()
    return request_json(base+"/api/v1/search",data,auth)

def health():
    base,auth=api_target()
    try:return request_json(base+"/api/v1/readiness",headers=auth),0
    except urllib.error.HTTPError as e:
        if e.code!=503:raise
        raw=e.read(8193)
        if len(raw)>8192:raise ValueError("oversize readiness")
        data=json.loads(raw)
        if not isinstance(data,dict) or set(data.get("sources",{}))!={"web","library"}:raise ValueError("invalid readiness")
        return data,2
def main():
    p=argparse.ArgumentParser(prog="goreecloud-search")
    p.add_argument("--version",action="version",version=VERSION)
    p.add_argument("query",nargs="?")
    p.add_argument("--scope",choices=["web","news","images","videos","library","all"],default="library")
    p.add_argument("--page",type=int,default=1)
    p.add_argument("--safe",type=int,choices=[1,2],default=2)
    p.add_argument("--time-range",choices=["day","month","year"],default="")
    p.add_argument("--language",choices=LANGUAGES,default="",help="Explicit web language/region; does not affect library")
    p.add_argument("--confirm-upstream",action="store_true")
    p.add_argument("--json",action="store_true")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--calculate",action="store_true")
    group.add_argument("--health",action="store_true")
    group.add_argument("--convert",action="store_true")
    group.add_argument("--date",action="store_true")
    a=p.parse_args()
    try:
        if a.health:
            data,code=health();print(json.dumps(data,ensure_ascii=True));return code
        q=a.query if a.query is not None else getpass.getpass("Search query: ")
        if a.calculate or a.convert or a.date:
            r=date_calculate(q) if a.date else convert(q) if a.convert else calculate(q)
            if r is None:raise ValueError("invalid local calculation")
            print(json.dumps(r,ensure_ascii=True));return 0
        r=query(q,a.scope,a.safe,a.page,a.confirm_upstream,a.time_range,a.language)
        if a.json: print(json.dumps(r,ensure_ascii=False))
        else:
            for item in r["results"]:
                # JSON escapes terminal controls in untrusted upstream content.
                print(json.dumps(item["title"],ensure_ascii=True),item["url"].encode("unicode_escape").decode())
                print(json.dumps(item["snippet"],ensure_ascii=True))
            print("Sources:",json.dumps(r["sources"]))
    except Exception:
        print("Search failed; check configuration and service health.",file=sys.stderr)
        return 1
    return 0
if __name__=="__main__": sys.exit(main())
