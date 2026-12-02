"""Owner or Mesh client; the query is sent only to the configured GoreeCloud API."""
import argparse, getpass, json, os, sys, urllib.parse
from search import endpoint, request_json, validate, VERSION
def query(q, scope="web", safe=2, page=1, confirm_upstream=False):
    data={"q":q,"scope":scope,"safe":safe,"page":page,"confirm_upstream":confirm_upstream}
    validate(data)
    key=os.environ.get("SEARCH_API_KEY","")
    base=endpoint("SEARCH_URL","http://127.0.0.1:8787")
    target=urllib.parse.urlsplit(base)
    if target.scheme!="https" and target.hostname not in ("127.0.0.1","localhost","::1"):
        raise ValueError("TLS required for remote API")
    return request_json(base+"/api/v1/search", data,
                        {"Authorization":"Bearer "+key} if key else {})
def main():
    p=argparse.ArgumentParser(prog="goreecloud-search")
    p.add_argument("--version",action="version",version=VERSION)
    p.add_argument("query",nargs="?")
    p.add_argument("--scope",choices=["web","news","images","videos","library","all"],default="library")
    p.add_argument("--page",type=int,default=1)
    p.add_argument("--safe",type=int,choices=[1,2],default=2)
    p.add_argument("--confirm-upstream",action="store_true")
    p.add_argument("--json",action="store_true")
    a=p.parse_args()
    try:
        q=a.query if a.query is not None else getpass.getpass("Search query: ")
        r=query(q,a.scope,a.safe,a.page,a.confirm_upstream)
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
