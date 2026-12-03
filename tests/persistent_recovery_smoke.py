"""Opt-in Docker qualification: disposable public index backup, restore and restart.
Uses the already reviewed, locally available Meilisearch image; no production access.
Run from the repository with PYTHONPATH=. python3 tests/persistent_recovery_smoke.py.
"""
import json, os, pathlib, secrets, subprocess, tempfile, time, urllib.request
from contextlib import contextmanager
from unittest.mock import patch
from index_bundle import build, parse, restore, update_settings
from index_cli import ingest, prepare
from search import library

IMAGE="getmeili/meilisearch@sha256:8b57fc3c7f46535ddef3828df1538465ac19d892eb57c9a10da6df0880bd5856"
LABEL="goreecloud.scope=search-recovery-qualification"

def docker(*args):
    return subprocess.check_output(["docker",*args],text=True).strip()

@contextmanager
def fixture(root, suffix):
    name="gc-search-recovery-"+secrets.token_hex(8)+"-"+suffix
    volume=name+"-volume"
    if name in docker("ps","-a","--format","{{.Names}}").splitlines() or volume in docker("volume","ls","-q").splitlines():
        raise RuntimeError("fixture collision")
    master=secrets.token_hex(32)
    envfile=root/(suffix+".env")
    envfile.write_text("MEILI_MASTER_KEY="+master+"\nMEILI_ENV=production\nMEILI_NO_ANALYTICS=true\n")
    envfile.chmod(0o600)
    created=started=False
    try:
        docker("volume","create","--label",LABEL,volume);created=True
        docker("run","--pull=never","-d","--name",name,"--label",LABEL,"--env-file",str(envfile),"--memory","512m","--cpus","1","--pids-limit","80","--cap-drop","ALL","--security-opt","no-new-privileges","--mount","type=volume,source="+volume+",target=/meili_data","--tmpfs","/tmp:rw,noexec,nosuid,size=32m","-p","127.0.0.1::7700",IMAGE);started=True
        def address():
            return "http://127.0.0.1:"+docker("port",name,"7700/tcp").rsplit(":",1)[1]
        base=address()
        def req(path,data=None):
            r=urllib.request.Request(base+path,data=None if data is None else json.dumps(data).encode(),headers={"Authorization":"Bearer "+master,"Content-Type":"application/json"})
            with urllib.request.urlopen(r,timeout=3) as response:return json.load(response)
        def healthy():
            for _ in range(50):
                try:
                    if req("/health")["status"]=="available":return
                except OSError:pass
                time.sleep(.2)
            raise RuntimeError("fixture health failed")
        healthy()
        uid=req("/indexes",{"uid":"public_documents","primaryKey":"id"})["taskUid"]
        for _ in range(50):
            if req("/tasks/"+str(uid))["status"]=="succeeded":break
            time.sleep(.2)
        else:raise RuntimeError("fixture index setup failed")
        keys={}
        for n,actions in [("SEARCH",["search"]),("INGEST",["documents.add","tasks.get"]),("BACKUP",["documents.get","settings.get"]),("SETTINGS_RESTORE",["settings.update","tasks.get"])]:
            keys["MEILI_"+n+"_KEY"]=req("/keys",{"name":"synthetic "+n,"actions":actions,"indexes":["public_documents"],"expiresAt":None})["key"]
        def restart():
            nonlocal base
            docker("restart","--time","10",name);base=address();healthy();return base
        yield dict(keys,MEILI_URL=base),restart
    finally:
        try:
            if started:docker("rm","-f",name)
        finally:
            try:
                if created:docker("volume","rm",volume)
            finally:envfile.unlink(missing_ok=True)

def main():
    docker("image","inspect",IMAGE) # refuse missing image, no automatic pull
    settings={"searchableAttributes":["title","description"],"displayedAttributes":["url","title","description"],"rankingRules":["words","typo","proximity","attribute","sort","exactness"],"stopWords":["the"],"synonyms":{"flower":["orchid"]}}
    docs=prepare(json.dumps([{"public":True,"url":"https://example.org/orchid","title":"Orchid","description":"Synthetic public record"}]).encode())
    with tempfile.TemporaryDirectory(prefix="gc-search-recovery-") as tmp:
        root=pathlib.Path(tmp)
        with fixture(root,"source") as (env,restart),patch.dict(os.environ,env,clear=True):
            update_settings(settings,{"Authorization":"Bearer "+env["MEILI_SETTINGS_RESTORE_KEY"]})
            ingest(docs)
            os.environ["MEILI_URL"]=restart()
            bundle,n=build()
            assert n==1 and library("flower","library",2,1)[0][0]["title"]=="Orchid"
            data,restored=parse(bundle)
        with fixture(root,"target") as (env,restart),patch.dict(os.environ,env,clear=True):
            restore(data,restored)
            os.environ["MEILI_URL"]=restart()
            exact,n=build()
            assert exact==bundle and n==1 and library("flower","library",2,1)[0][0]["title"]=="Orchid"
            try:restore(data,restored)
            except ValueError:pass
            else:raise AssertionError("nonempty target allowed")
    print("PERSISTENT_BACKUP_RESTORE_RESTART_PASS")

if __name__=="__main__":main()
