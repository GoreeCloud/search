"""Versioned public-only recovery bundle. Never exports credentials or arbitrary settings."""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
import unicodedata
from index_cli import prepare, read_private, ingest, MAX_BYTES
from index_recovery import export_records, write_new
from search import endpoint, request_json, OPENER

FIELDS={"id","url","title","description","*"}
RULES={"words","typo","proximity","attribute","sort","exactness"}
SETTINGS=("searchableAttributes","displayedAttributes","rankingRules","stopWords","synonyms")
FORMAT="goreecloud-search-public-v1"

def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()

def strings(value, maximum, size, allowed=None):
    if not isinstance(value,list) or len(value)>maximum or any(
        not isinstance(x,str) or not 1<=len(x)<=size or any(unicodedata.category(c) in ("Cc","Cf","Cs") for c in x)
        or (allowed is not None and x not in allowed) for x in value):
        raise ValueError("unsupported setting")
    if len(set(value))!=len(value):raise ValueError("duplicate setting")
    return value

def settings_subset(value):
    if not isinstance(value,dict) or set(value)!=set(SETTINGS):raise ValueError("unsupported settings")
    for name in ("searchableAttributes","displayedAttributes"):strings(value[name],4,32,FIELDS)
    strings(value["rankingRules"],6,32,RULES)
    strings(value["stopWords"],200,64)
    synonyms=value["synonyms"]
    if not isinstance(synonyms,dict) or len(synonyms)>100:raise ValueError("unsupported synonyms")
    for key,values in synonyms.items():
        strings([key],1,64);strings(values,20,64)
    return value

def key_for(name):
    key=os.environ.get(name,"")
    if not key:raise ValueError("scoped key unavailable")
    # A restore key must be distinct from read, search and master keys.
    if name=="MEILI_SETTINGS_RESTORE_KEY" and key in (os.environ.get("MEILI_BACKUP_KEY"),os.environ.get("MEILI_SEARCH_KEY"),os.environ.get("MEILI_MASTER_KEY"),os.environ.get("MEILI_INGEST_KEY")):
        raise ValueError("distinct settings restore key required")
    return {"Authorization":"Bearer "+key}

def read_settings(auth):
    raw=request_json(endpoint("MEILI_URL","http://127.0.0.1:7700")+"/indexes/public_documents/settings",headers=auth)
    return settings_subset({name:raw[name] for name in SETTINGS})

def build():
    raw,count=export_records()
    records=json.loads(raw)
    body={"format":FORMAT,"index":"public_documents","settings":read_settings(key_for("MEILI_BACKUP_KEY")),"records":sorted(records,key=lambda r:r["url"])}
    bundle=dict(body,sha256=hashlib.sha256(canonical(body)).hexdigest())
    data=canonical(bundle)+b"\n"
    if len(data)>MAX_BYTES:raise ValueError("bundle too large")
    return data,count

def parse(raw):
    if len(raw)>MAX_BYTES:raise ValueError("bundle too large")
    data=json.loads(raw)
    if not isinstance(data,dict) or set(data)!={"format","index","settings","records","sha256"}:raise ValueError("invalid bundle")
    digest=data.pop("sha256")
    if not isinstance(digest,str) or digest!=hashlib.sha256(canonical(data)).hexdigest():raise ValueError("integrity mismatch")
    if data["format"]!=FORMAT or data["index"]!="public_documents":raise ValueError("wrong index or version")
    settings_subset(data["settings"])
    if not isinstance(data["records"],list):raise ValueError("invalid records")
    docs=prepare(canonical(data["records"])) if data["records"] else []
    if len(docs)!=len(data["records"]):raise ValueError("duplicate documents")
    return data,docs

def update_settings(settings,auth):
    base=endpoint("MEILI_URL","http://127.0.0.1:7700")
    req=urllib.request.Request(base+"/indexes/public_documents/settings",data=canonical(settings),headers={**auth,"Content-Type":"application/json"},method="PATCH")
    with OPENER.open(req,timeout=6) as response:
        raw=response.read(8193)
    if len(raw)>8192:raise ValueError("oversize task receipt")
    uid=json.loads(raw).get("taskUid")
    if type(uid) is not int:raise ValueError("invalid task receipt")
    for _ in range(60):
        state=request_json(base+"/tasks/"+str(uid),headers=auth).get("status")
        if state=="succeeded":return
        if state in ("failed","canceled"):raise ValueError("settings task failed")
        time.sleep(.25)
    raise ValueError("settings task uncertain")

def restore(data,docs):
    # Target must already exist and be empty; operator must exclude concurrent writers.
    # No deletion, no automatic retries or overwrite of existing documents.
    key_for("MEILI_BACKUP_KEY")
    auth=key_for("MEILI_SETTINGS_RESTORE_KEY")
    key_for("MEILI_INGEST_KEY")
    _,count=export_records()
    if count!=0:raise ValueError("target index not empty")
    update_settings(data["settings"],auth)
    if docs:ingest(docs)
    fresh,_=build()
    # Compare canonical logical content, independent of record ordering.
    expected=sorted(data["records"],key=lambda r:r["url"])
    rebuilt,_=parse(fresh)
    data=dict(data,records=expected)
    if rebuilt!=data:raise ValueError("restore readback mismatch")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    out=sub.add_parser("export");out.add_argument("--output",required=True);out.add_argument("--confirm-public",action="store_true")
    rec=sub.add_parser("restore");rec.add_argument("--input",required=True);rec.add_argument("--apply",action="store_true");rec.add_argument("--confirm-empty-exclusive-target",action="store_true")
    a=p.parse_args()
    try:
        if a.action=="export":
            if not a.confirm_public:raise ValueError("explicit public confirmation required")
            raw,count=build();write_new(a.output,raw);print(json.dumps({"status":"exported","count":count}))
        else:
            data,docs=parse(read_private(a.input))
            if a.apply:
                if not a.confirm_empty_exclusive_target:raise ValueError("exclusive fresh target confirmation required")
                restore(data,docs)
            print(json.dumps({"status":"verified" if a.apply else "dry-run","count":len(docs)}))
    except Exception:
        print("Bundle operation rejected or incomplete. Inspect the exclusive target and task state before retrying.",file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
