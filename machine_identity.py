"""Opt-in Authentik introspection resource-server candidate; no local JWT decoding."""
import base64
import json
import os
import time
import urllib.parse
import urllib.request
import urllib.error
import hmac

# Do not permit redirects or ambient proxy configuration for credentials.
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
SCOPES={"search.library","search.web","search.health"}
MAX_RESPONSE=16384

def strict_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError("duplicate introspection claim")
        result[key]=value
    return result

def reject_constant(value):
    raise ValueError("non-finite JSON value")

class Denied(Exception):pass
class Unavailable(Exception):pass

def config():
    url=os.environ.get("IDENTITY_INTROSPECTION_URL","")
    p=urllib.parse.urlsplit(url)
    if (p.scheme!="https" or not p.hostname or p.username or p.password or
        p.query or p.fragment or p.path!="/application/o/introspect/"):
        raise ValueError("fixed HTTPS introspection URL required")
    issuer=os.environ.get("IDENTITY_ISSUER","")
    q=urllib.parse.urlsplit(issuer)
    if q.scheme!="https" or q.netloc!=p.netloc or q.username or q.password or q.query or q.fragment or not q.path.startswith("/application/o/"):
        raise ValueError("issuer must match configured HTTPS authority")
    audience=os.environ.get("IDENTITY_AUDIENCE","")
    client=os.environ.get("IDENTITY_INTROSPECTION_CLIENT","")
    secret=os.environ.get("IDENTITY_INTROSPECTION_SECRET","")
    subject=os.environ.get("IDENTITY_ALLOWED_SUBJECT","")
    caller=os.environ.get("IDENTITY_ALLOWED_CLIENT","")
    if not all(1<=len(v)<=512 and all(33<=ord(c)<=126 for c in v) for v in (audience,client,secret,subject,caller)) or len(secret)<32:
        raise ValueError("invalid scoped identity configuration")
    for name in ("SEARCH_API_KEY","SEARXNG_SERVICE_TOKEN","MEILI_SEARCH_KEY","MEILI_MASTER_KEY"):
        if hmac.compare_digest(secret,os.environ.get(name,"")):raise ValueError("distinct credential required")
    return url,issuer,audience,client,secret,subject,caller

def inspect_token(header):
    if not isinstance(header,str) or not header.startswith("Bearer "):raise Denied()
    token=header[7:]
    if not 16<=len(token)<=8192 or any(not 33<=ord(c)<=126 for c in token):raise Denied()
    try:url,issuer,audience,client,secret,subject,caller=config()
    except Exception:raise Unavailable() from None
    # RFC 6749 client authentication: form-encode before Basic encoding.
    credentials=urllib.parse.quote_plus(client)+":"+urllib.parse.quote_plus(secret)
    auth=base64.b64encode(credentials.encode()).decode()
    data=urllib.parse.urlencode({"token":token,"token_type_hint":"access_token"}).encode()
    req=urllib.request.Request(url,data=data,headers={"Authorization":"Basic "+auth,"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},method="POST")
    try:
        with OPENER.open(req,timeout=3) as response:
            raw=response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE:raise ValueError()
        claims=json.loads(raw,object_pairs_hook=strict_object,parse_constant=reject_constant)
        if not isinstance(claims,dict):raise ValueError()
    except Exception:raise Unavailable() from None
    now=int(time.time())
    aud=claims.get("aud")
    scopes=claims.get("scope")
    if (claims.get("active") is not True or claims.get("iss")!=issuer or
        ("token_type" in claims and (not isinstance(claims["token_type"],str) or claims["token_type"].lower()!="bearer")) or
        not (aud==audience or (isinstance(aud,list) and aud==[audience])) or
        claims.get("sub")!=subject or claims.get("client_id")!=caller or
        type(claims.get("exp")) is not int or not now<claims["exp"]<=now+3600 or
        ("nbf" in claims and (type(claims["nbf"]) is not int or claims["nbf"]>now)) or
        not isinstance(scopes,str) or len(scopes)>512):
        raise Denied()
    granted=set(scopes.split())
    if not granted.intersection(SCOPES):raise Denied()
    return granted.intersection(SCOPES)

def required(scope):
    if scope=="library":return {"search.library"}
    if scope=="all":return {"search.library","search.web"}
    return {"search.web"}
