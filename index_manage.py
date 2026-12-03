"""Owner-local public-index inspection and conditional single-record removal."""
import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

from index_cli import prepare, read_private
from search import endpoint, request_json, OPENER

INDEX="/indexes/public_documents"
def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()

def target(url):
    return prepare(canonical([{"url":url,"title":"Public record","description":"","public":True}]))[0]["id"]

def credentials():
    key=os.environ.get("MEILI_MANAGE_KEY","")
    if not key or any(hmac.compare_digest(key,os.environ.get(n,"")) for n in
        ("MEILI_MASTER_KEY","MEILI_SEARCH_KEY","MEILI_INGEST_KEY","MEILI_BACKUP_KEY","MEILI_SETTINGS_RESTORE_KEY","SEARCH_API_KEY","SEARXNG_SERVICE_TOKEN")):
        raise ValueError("distinct scoped management key required")
    return {"Authorization":"Bearer "+key}

def inspect(url,auth):
    uid=target(url)
    base=endpoint("MEILI_URL","http://127.0.0.1:7700")
    try:
        record=request_json(base+INDEX+"/documents/"+uid,headers=auth)
    except urllib.error.HTTPError as e:
        if e.code==404:
            # Only a typed document_not_found means absence, not a missing index or route.
            raw=e.read(8193)
            if len(raw)<=8192 and json.loads(raw).get("code")=="document_not_found":return None
        raise
    if set(record)!={"id","url","title","description"} or record["id"]!=uid or record["url"]!=url:
        raise ValueError("unexpected record")
    prepare(canonical([{"url":record["url"],"title":record["title"],"description":record["description"],"public":True}]))
    return {"id":uid,"sha256":hashlib.sha256(canonical(record)).hexdigest(),"record":record}

def remove(url,expected,auth):
    current=inspect(url,auth)
    if not current or not hmac.compare_digest(current["sha256"],expected):
        raise ValueError("record absent or revision changed")
    base=endpoint("MEILI_URL","http://127.0.0.1:7700")
    req=urllib.request.Request(base+INDEX+"/documents/"+current["id"],headers=auth,method="DELETE")
    with OPENER.open(req,timeout=6) as response:raw=response.read(8193)
    if len(raw)>8192:raise ValueError("oversize task")
    uid=json.loads(raw).get("taskUid")
    if type(uid) is not int or uid<0:raise ValueError("invalid task")
    for _ in range(40):
        receipt=request_json(base+"/tasks/"+str(uid),headers=auth)
        if receipt.get("status")=="succeeded":break
        if receipt.get("status") in ("failed","canceled"):raise ValueError("task failed")
        time.sleep(.25)
    else:raise ValueError("task uncertain")
    if inspect(url,auth) is not None:raise ValueError("record still present")
    return uid

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,help="Owner-only JSON file containing exactly one public URL")
    p.add_argument("--apply",action="store_true")
    p.add_argument("--expected",help="SHA256 from prior inspection")
    p.add_argument("--confirm-exclusive-writer",action="store_true")
    a=p.parse_args()
    try:
        data=json.loads(read_private(a.input))
        if not isinstance(data,dict) or set(data)!={"url"}:raise ValueError("one URL required")
        url=data["url"];target(url)
        auth=credentials()
        if a.apply:
            if not a.confirm_exclusive_writer or not a.expected or len(a.expected)!=64 or any(c not in "0123456789abcdef" for c in a.expected):raise ValueError("exclusive maintenance and revision confirmation required")
            task=remove(url,a.expected,auth);print(json.dumps({"status":"verified-removed","task":task}))
        else:
            record=inspect(url,auth);print(json.dumps({"status":"present","sha256":record["sha256"],"id":record["id"]} if record else {"status":"absent"}))
    except Exception:
        print("Management operation rejected or uncertain; inspect the exact public index and task state before retrying.",file=sys.stderr);return 1
    return 0

if __name__=="__main__":sys.exit(main())
