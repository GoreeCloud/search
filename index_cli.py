"""Owner-local explicit public-only ingestion. Never accepts a private connector."""
import argparse
import hashlib
import ipaddress
import urllib.parse
import json
import os
import stat
import sys
import time
from pathlib import Path
from search import endpoint, request_json, result

MAX_BYTES = 262144
MAX_DOCS = 100

def prepare(raw):
    if len(raw)>MAX_BYTES: raise ValueError("input too large")
    values=json.loads(raw)
    if not isinstance(values,list) or not 1<=len(values)<=MAX_DOCS: raise ValueError("invalid batch")
    docs={}
    for item in values:
        if not isinstance(item,dict) or set(item)!={"url","title","description","public"} or item["public"] is not True:
            raise ValueError("explicit public designation required")
        if any(not isinstance(item[k],str) for k in ("url","title","description")):raise ValueError("invalid text")
        if not 1<=len(item["title"])<=300 or len(item["description"])>700:raise ValueError("invalid field length")
        normalized=result(item,"library")
        if not normalized or not item["url"].startswith("https://"):raise ValueError("HTTPS URL required")
        parsed=urllib.parse.urlsplit(item["url"])
        host=parsed.hostname.rstrip(".").lower()
        if parsed.query or parsed.fragment or "." not in host or host.endswith((".local",".internal",".localhost",".lan",".home")):
            raise ValueError("only clean public HTTPS links accepted")
        try: address=ipaddress.ip_address(host)
        except ValueError: address=None
        if address is not None and not address.is_global:raise ValueError("private address rejected")
        # No remote fetch; owner still must verify content is genuinely public.
        uid=hashlib.sha256(item["url"].encode()).hexdigest()
        docs[uid]={"id":uid,"url":item["url"],"title":item["title"],"description":item["description"]}
    return list(docs.values())

def read_private(path):
    flags=os.O_RDONLY | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0)
    fd=os.open(path,flags)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077:
            raise ValueError("owner-only regular file required")
        return f.read(MAX_BYTES+1)

def ingest(docs):
    key=os.environ.get("MEILI_INGEST_KEY","")
    if not key:raise ValueError("ingest key unavailable")
    base=endpoint("MEILI_URL","http://127.0.0.1:7700")
    auth={"Authorization":"Bearer "+key}
    task=request_json(base+"/indexes/public_documents/documents?primaryKey=id",docs,auth)
    uid=task.get("taskUid")
    if type(uid) is not int:raise ValueError("invalid task receipt")
    for _ in range(20):
        receipt=request_json(base+"/tasks/"+str(uid),headers=auth)
        if receipt.get("status")=="succeeded":return uid
        if receipt.get("status") in ("failed","canceled"):raise ValueError("index task failed")
        time.sleep(.25)
    raise ValueError("task status uncertain; review before retrying")

def main():
    p=argparse.ArgumentParser(description="Explicit public-only index ingestion; dry-run by default")
    p.add_argument("--input",required=True)
    p.add_argument("--apply",action="store_true")
    p.add_argument("--confirm-public",action="store_true")
    a=p.parse_args()
    try:
        docs=prepare(read_private(a.input))
        if a.apply:
            if not a.confirm_public:raise ValueError("explicit confirmation required")
            uid=ingest(docs)
            print(json.dumps({"status":"verified","count":len(docs),"task":uid}))
        else:print(json.dumps({"status":"dry-run","count":len(docs)}))
    except Exception:
        print("Index operation rejected or unverified. Review scope, key, input and task state.",file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":sys.exit(main())
