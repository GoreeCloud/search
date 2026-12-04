"""Bounded logical backup of explicitly public index records; no deletion or master key."""
import argparse
import json
import os
import sys
from index_cli import prepare, MAX_BYTES, MAX_DOCS
from search import endpoint, request_json

def export_records():
    key=os.environ.get("MEILI_BACKUP_KEY","")
    if not key:raise ValueError("backup key unavailable")
    base=endpoint("MEILI_URL","http://127.0.0.1:7700")
    # Refuse incomplete exports, including a concurrent size change.
    args="?limit=101&fields=url,title,description"
    value=request_json(base+"/indexes/public_documents/documents"+args,headers={"Authorization":"Bearer "+key})
    records=value.get("results")
    total=value.get("total")
    if type(total) is not int or not isinstance(records,list) or total!=len(records) or total>MAX_DOCS:
        raise ValueError("index exceeds bounded export or changed")
    public=[dict(item,public=True) for item in records]
    raw=json.dumps(public,ensure_ascii=False,indent=2).encode()+b"\n"
    if len(raw)>MAX_BYTES:raise ValueError("export too large")
    if public:prepare(raw)
    return raw,len(public)

def write_new(path, raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())

def main():
    p=argparse.ArgumentParser(description="Bounded public index logical export")
    p.add_argument("--output",required=True)
    p.add_argument("--confirm-public",action="store_true")
    a=p.parse_args()
    try:
        if not a.confirm_public:raise ValueError("explicit public confirmation required")
        raw,count=export_records()
        write_new(a.output,raw)
        print(json.dumps({"status":"exported","count":count}))
    except Exception:
        print("Export rejected or incomplete; inspect scope and output.",file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
