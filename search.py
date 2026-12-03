"""GoreeCloud Search developer preview; no third-party runtime dependencies."""
import argparse
import concurrent.futures
import hmac
import json
import os
import signal
import threading
import time
from collections import deque
import urllib.parse
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from search_features import fuse, plain_text
import machine_identity

VERSION = "0.4.0-dev"
ROOT = Path(__file__).resolve().parent
LANGUAGES = ("","all","en","en-US","en-GB","en-CA","en-AU","es","es-ES","es-MX","fr","fr-CA","de","it","pt","pt-BR","ja","ko","zh-CN","zh-TW")
SCOPES = ("web", "news", "images", "videos", "library", "all")
CATEGORIES = {"web": "general", "news": "news", "images": "images", "videos": "videos", "all": "general"}
SLOTS = threading.BoundedSemaphore(4)
POOL = concurrent.futures.ThreadPoolExecutor(max_workers=8)
MAX_RESPONSE = 2_000_000

class RateLimit:
    def __init__(self, maximum=60, window=60):
        self.maximum, self.window = maximum, window
        self.starts=deque()
        self.lock=threading.Lock()
    def admit(self, now=None):
        now=time.monotonic() if now is None else now
        with self.lock:
            while self.starts and now-self.starts[0]>=self.window:self.starts.popleft()
            if len(self.starts)>=self.maximum:return False
            self.starts.append(now);return True


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def request_json(url, data=None, headers=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Accept": "application/json", "Content-Type": "application/json",
        **(headers or {})})
    with OPENER.open(req, timeout=6) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("oversize upstream response")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("invalid upstream response")
    return result

def endpoint(name, default=""):
    value = os.environ.get(name, default).rstrip("/")
    parts = urllib.parse.urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("invalid service endpoint")
    return value

def validate(data):
    if not isinstance(data, dict) or set(data) - {"q", "scope", "safe", "page", "confirm_upstream", "time_range", "language"}:
        raise ValueError("invalid search fields")
    q = data.get("q")
    if not isinstance(q, str) or not 1 <= len(q.strip()) <= 400 or any(ord(c) < 32 for c in q):
        raise ValueError("enter 1–400 characters")
    scope, safe, page = data.get("scope", "web"), data.get("safe", 2), data.get("page", 1)
    if not isinstance(scope, str) or scope not in SCOPES or type(safe) is not int or safe not in (1, 2) or type(page) is not int or not 1 <= page <= 10:
        raise ValueError("invalid scope, safe-search level or page")
    consent = data.get("confirm_upstream", False)
    if type(consent) is not bool or (scope != "library" and not consent):
        raise ValueError("external search consent required")
    period=data.get("time_range","")
    if not isinstance(period,str) or period not in ("","day","month","year") or (period and scope=="library"):
        raise ValueError("invalid time range")
    language=data.get("language","")
    if not isinstance(language,str) or language not in LANGUAGES or (language and scope=="library"):
        raise ValueError("invalid web language or region")
    return q.strip(), scope, safe, page

def publication_day(value):
    """Normalize explicit calendar dates only; never infer timezones or relative dates."""
    import datetime,re
    if not isinstance(value,str) or len(value)>80:return None
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
            return datetime.date.fromisoformat(value).isoformat()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})",value):
            stamp=datetime.datetime.fromisoformat(value.replace("Z","+00:00"))
            return stamp.astimezone(datetime.timezone.utc).date().isoformat()
    except (ValueError,OverflowError):pass
    return None

def result(item, source, scope=None):
    if not isinstance(item, dict):
        return None
    url = item.get("url")
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c)<33 for c in url) or "\\" in url:
        return None
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            return None
        domain = parsed.hostname
    except ValueError:
        return None
    def text(key, limit):
        value = item.get(key, "")
        return plain_text(value,limit)
    out={"url": url, "title": text("title", 300) or domain,
            "snippet": text("content", 700) or text("description", 700),
            "domain": domain, "source": source}
    if source=="web" and scope in ("images","videos","news"):
        # Inert metadata only. Never relay iframe, thumbnail or arbitrary remote media URLs.
        media={"kind":scope}
        for key in ("resolution","img_format","author","pubdate"):
            value=text(key,100)
            if value:media[key]=value
        if scope=="news":
            day=publication_day(item.get("pubdate"))
            if day:media["publication_day"]=day
        if scope=="videos":
            duration=item.get("duration")
            # Normalize only known bounded integer seconds or clock strings; no remote player.
            if type(duration) is int and 0<duration<=604800:
                h,rest=divmod(duration,3600);m,sec=divmod(rest,60)
                media["duration"]=f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"
            elif isinstance(duration,str) and len(duration)<=12:
                import re
                if re.fullmatch(r"(?:[0-9]{1,3}:)?[0-5]?[0-9]:[0-5][0-9]",duration):media["duration"]=duration
        out["media"]=media
    return out

def searxng_target():
    """A separately enrolled gateway credential is never sent over plaintext."""
    base = endpoint("SEARXNG_URL", "http://127.0.0.1:8888")
    key = os.environ.get("SEARXNG_SERVICE_TOKEN", "")
    if not key:
        return base, {}
    if urllib.parse.urlsplit(base).scheme != "https" or not 32 <= len(key) <= 2048 or not all(
        char.isascii() and (char.isalnum() or char in "-._~+/=") for char in key
    ):
        raise ValueError("invalid SearXNG service credential configuration")
    if any(hmac.compare_digest(key.encode(), os.environ.get(name, "").encode()) for name in
           ("SEARCH_API_KEY", "MEILI_SEARCH_KEY", "MEILI_MASTER_KEY")):
        raise ValueError("SearXNG service credential must be distinct")
    return base, {"Authorization": "Bearer " + key}


def web(q, scope, safe, page, time_range="", language=""):
    fields={"q":q,"format":"json","categories":CATEGORIES[scope],"safesearch":safe,"pageno":page}
    if time_range:fields["time_range"]=time_range
    if language:fields["language"]=language
    payload=urllib.parse.urlencode(fields).encode()
    base, auth = searxng_target()
    req = urllib.request.Request(base + "/search", data=payload, headers={
        "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded", **auth})
    with OPENER.open(req, timeout=6) as response:
        raw = response.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE: raise ValueError("oversize upstream response")
    data = json.loads(raw)
    return data["results"], bool(data.get("unresponsive_engines"))

def library(q, scope, safe, page):
    key = os.environ.get("MEILI_SEARCH_KEY", "")
    if not key: raise ValueError("library search not configured")
    data = request_json(endpoint("MEILI_URL", "http://127.0.0.1:7700") + "/indexes/public_documents/search",
        {"q": q, "limit": 20, "offset": (page-1)*20,
         "attributesToRetrieve": ["url","title","description"]}, {"Authorization": "Bearer " + key})
    return data["hits"], False

def search(data):
    q, scope, safe, page = validate(data)
    sources = ["web", "library"] if scope == "all" else ["library" if scope == "library" else "web"]
    if not SLOTS.acquire(blocking=False):
        return {"results": [], "sources": {s: "busy" for s in sources}, "page": page}
    try:
        futures = {s: POOL.submit(library if s=="library" else web, q, scope, safe, page, **({k:data[k] for k in ("time_range","language") if data.get(k)} if s=="web" else {})) for s in sources}
        status, groups = {}, {}
        for s, future in futures.items():
            try:
                entries, partial = future.result()
                if not isinstance(entries, list): raise ValueError("invalid results")
                status[s] = "partial" if partial else "ok"
                groups[s] = [entry for item in entries[:30] if (entry := result(item, s, scope))]
            except Exception:
                status[s] = "unavailable"
        results=fuse(groups,sources)
        return {"results":results,"sources":status,"page":page}
    finally:
        SLOTS.release()

def web_readiness():
    try:
        base, auth = searxng_target()
        req = urllib.request.Request(base + "/healthz", headers={"Accept": "application/json", **auth})
        with OPENER.open(req, timeout=3) as response:
            return "reachable" if response.status == 200 else "unavailable"
    except urllib.error.HTTPError as error:
        return "denied" if error.code in (401, 403) else "unavailable"
    except Exception:
        return "unavailable"


def library_readiness():
    # The generic /health route does not verify index provisioning or scoped access.
    # This fixed empty query stays in the dedicated public index and returns no fields.
    key = os.environ.get("MEILI_SEARCH_KEY", "")
    if not key:
        return "not_configured"
    try:
        base = endpoint("MEILI_URL", "http://127.0.0.1:7700")
        value = request_json(base + "/indexes/public_documents/search",
            {"q": "", "limit": 1, "attributesToRetrieve": []},
            {"Authorization": "Bearer " + key})
        return "reachable" if isinstance(value.get("hits"), list) else "unavailable"
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            return "denied"
        return "not_configured" if error.code == 404 else "unavailable"
    except Exception:
        return "unavailable"


def readiness():
    if not SLOTS.acquire(False):
        return {"web": "busy", "library": "busy"}
    try:
        web_future = POOL.submit(web_readiness)
        lib_future = POOL.submit(library_readiness)
        return {"web": web_future.result(), "library": lib_future.result()}
    finally:
        SLOTS.release()

STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/local-tools.js": ("local-tools.js", "text/javascript; charset=utf-8"), "/date-tools.js": ("date-tools.js", "text/javascript; charset=utf-8"), "/collection-tools.js": ("collection-tools.js", "text/javascript; charset=utf-8"), "/unit-definitions.js": ("unit-definitions.js", "text/javascript; charset=utf-8"), "/unit-tools.js": ("unit-tools.js", "text/javascript; charset=utf-8"), "/preferences.js": ("preferences.js", "text/javascript; charset=utf-8"), "/favicon.svg": ("brand/app-icon.svg", "image/svg+xml"), "/logo.svg": ("brand/logo.svg", "image/svg+xml"), "/logo-dark.svg": ("brand/logo-dark.svg", "image/svg+xml"),
          "/app.css": ("app.css", "text/css; charset=utf-8"), "/tokens.css": ("tokens.css", "text/css; charset=utf-8")}
class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)
    def log_message(self, *args):
        pass
    def send(self, code, content, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)
    def json(self, code, value):
        self.send(code, json.dumps(value, ensure_ascii=False).encode())
    def machine_grants(self):
        if len(self.headers.get_all("Authorization",[]))!=1:
            self.json(401,{"error":"machine authentication denied"});return None
        try:return machine_identity.inspect_token(self.headers.get("Authorization",""))
        except machine_identity.Denied:
            self.json(401,{"error":"machine authentication denied"})
        except machine_identity.Unavailable:
            self.json(503,{"error":"identity unavailable"})
        return None
    def authorized(self):
        key=os.environ.get("SEARCH_API_KEY","")
        if len(self.headers.get_all("Authorization",[]))>1:return False
        return bool(not key or hmac.compare_digest(self.headers.get("Authorization","").encode(),("Bearer "+key).encode()))
    def do_GET(self):
        if self.path=="/api/v1/readiness":
            # No ambient browser credentials or external query.
            if os.environ.get("SEARCH_AUTH_MODE","preview")=="machine":
                if not self.server.rate.admit():return self.json(429,{"error":"request limit reached"})
                grants=self.machine_grants()
                if grants is None:return
                if "search.health" not in grants:return self.json(403,{"error":"scope denied"})
            else:
                if not self.authorized():return self.json(401,{"error":"authentication required"})
                if not self.server.rate.admit():return self.json(429,{"error":"request limit reached"})
            states=readiness()
            return self.json(200 if all(x=="reachable" for x in states.values()) else 503,{"sources":states,"probe":"web route health and scoped public index access; not live search qualification"})

        if self.path == "/healthz":
            return self.json(200, {"status":"alive","version":VERSION})
        if self.path == "/api/v1/capabilities":
            return self.json(200, {"version":VERSION,"scopes":SCOPES,"private_index":False,"query_history":False,"external_web_consent_required":True,"preview_auth_required":bool(os.environ.get("SEARCH_API_KEY")),"authentication_mode":os.environ.get("SEARCH_AUTH_MODE","preview"),"ranking":"reciprocal-rank-fusion","local_calculator":True,"readiness_path":"/api/v1/readiness","time_ranges":["day","month","year"],"web_languages":LANGUAGES})
        if self.path in STATIC and os.environ.get("SEARCH_AUTH_MODE","preview")=="preview":
            file, kind = STATIC[self.path]
            return self.send(200, (ROOT/"web"/file).read_bytes(), kind)
        self.json(404, {"error":"not found"})
    def do_POST(self):
        if self.path != "/api/v1/search":
            return self.json(404, {"error":"not found"})
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            return self.json(400, {"error":"invalid body framing"})
        origin = self.headers.get("Origin")
        allowed = os.environ.get("SEARCH_ORIGIN", "http://127.0.0.1:8787")
        if (origin and origin != allowed) or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.json(403, {"error":"cross-origin request denied"})
        # Preview bearer is owner-local only, not a production identity session.
        machine=os.environ.get("SEARCH_AUTH_MODE","preview")=="machine"
        if not machine and not self.authorized():
            return self.json(401, {"error":"authentication required"})
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error":"JSON required"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 8192: return self.json(413, {"error":"invalid body size"})
            data = json.loads(self.rfile.read(n))
            _,scope,_,_=validate(data)
            if not self.server.rate.admit():
                return self.json(429, {"error":"Search request limit reached; retry later."})
            if machine:
                grants=self.machine_grants()
                if grants is None:return
                if not machine_identity.required(scope)<=grants:return self.json(403,{"error":"scope denied"})
            value = search(data)
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return self.json(400, {"error":"invalid search request"})
        code = 200 if any(v in ("ok","partial") for v in value["sources"].values()) else 503
        return self.json(code,value)

class BoundedServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self,*args,**kwargs):
        self.rate=RateLimit()
        self.gate=threading.BoundedSemaphore(24)
        super().__init__(*args,**kwargs)
    def process_request(self, request, address):
        if not self.gate.acquire(False):
            self.shutdown_request(request)
            return
        try: super().process_request(request,address)
        except BaseException:
            self.gate.release()
            raise
    def process_request_thread(self, request, address):
        try: super().process_request_thread(request,address)
        finally: self.gate.release()
    def handle_error(self, request, address):
        pass

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=8787)
    args = parser.parse_args()
    mode=os.environ.get("SEARCH_AUTH_MODE","preview")
    if mode not in ("preview","machine"):parser.error("invalid authentication mode")
    if mode=="machine":
        if os.environ.get("SEARCH_API_KEY"):parser.error("preview and machine authentication cannot be combined")
        try:machine_identity.config()
        except Exception:parser.error("invalid machine identity configuration")
        if args.host not in ("127.0.0.1","localhost","::1"):
            parser.error("machine candidate is loopback-only pending qualified TLS ingress")
    elif args.host not in ("127.0.0.1", "::1", "localhost") and len(os.environ.get("SEARCH_API_KEY", "")) < 32:
        parser.error("non-loopback binding requires a strong preview API key")
    try:
        searxng_target()
    except ValueError:
        parser.error("invalid SearXNG endpoint or service credential configuration")
    server=BoundedServer((args.host,args.port),Handler)
    # Join admitted HTTP handlers before shutting down the upstream pool.
    # The embedded test server keeps its normal daemon-thread behavior.
    server.daemon_threads=False
    # shutdown() cannot run in the serve_forever thread. Signal handlers only
    # schedule a separate stopper; the main thread closes the listener.
    def stop(_signum,_frame):
        if getattr(server,"_stop_requested",False):return
        server._stop_requested=True
        threading.Thread(target=server.shutdown,daemon=True,name="search-shutdown").start()
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    try:
        server.serve_forever(poll_interval=.2)
    finally:
        server.server_close()
        POOL.shutdown(wait=True,cancel_futures=True)
