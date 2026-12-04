"""Pure, local search helpers. No network, persistence or arbitrary evaluation."""
import re
import unicodedata
from fractions import Fraction
from urllib.parse import urlsplit, urlunsplit, unquote_plus

TRACKING = {"utm_source","utm_medium","utm_campaign","utm_content","utm_term","utm_id","gclid","fbclid","msclkid"}
def dedup_key(url):
    p=urlsplit(url)
    # Preserve fragments, raw query encoding/order, and unfamiliar (possibly signed) fields.
    parts=p.query.split("&") if p.query else []
    if len(parts)>128:raise ValueError("too many query fields")
    names=[unquote_plus(x.partition("=")[0]).lower() for x in parts]
    safe_keys=TRACKING|{"id","page","p","q","lang"}
    query=p.query
    if all(n in safe_keys for n in names):
        query="&".join(x for x,n in zip(parts,names) if n not in TRACKING)
    return urlunsplit((p.scheme,p.netloc.lower(),p.path or "/",query,p.fragment))

def fuse(groups, sources):
    """Reciprocal rank fusion; score identical URLs across distinct sources once."""
    ranked={}
    for source in sources:
        seen=set()
        for i,item in enumerate(groups.get(source,[]),1):
            try:key=dedup_key(item["url"])
            except ValueError:key=item["url"]
            if key in seen:continue
            seen.add(key)
            if key not in ranked:ranked[key]=[0.0,dict(item),[],{}]
            ranked[key][0]+=1/(60+i)
            ranked[key][2].append(source)
            ranked[key][3][source]=dict(item)
    return [dict(x[1],sources=x[2],**({"variants":x[3]} if len(x[2])>1 else {})) for x in sorted(ranked.values(),key=lambda x:-x[0])]

def plain_text(value,limit):
    if not isinstance(value,str):return ""
    # Remove invisible control/format characters, but preserve ordinary line spaces.
    return "".join(" " if c.isspace() else c for c in value[:limit*2]
                   if c.isspace() or unicodedata.category(c) not in ("Cc","Cf","Cs"))[:limit]

CALC=re.compile(r"[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*([+*/-])[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*\Z")
PERCENT=re.compile(r"[ \t]*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*%[ \t]+of[ \t]+(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)[ \t]*\Z",re.IGNORECASE|re.ASCII)
def calculate(text):
    """One bounded exact rational operation, truncated to 16 decimal places."""
    if not isinstance(text,str) or len(text)>80:return None
    percent=PERCENT.fullmatch(text)
    if percent:
        value=Fraction(percent[1])*Fraction(percent[2])/100
    else:
        m=CALC.fullmatch(text)
        if not m:return None
        a,b=Fraction(m[1]),Fraction(m[3])
        if m[2]=="+":value=a+b
        elif m[2]=="-":value=a-b
        elif m[2]=="*":value=a*b
        elif not b:return None
        else:value=a/b
    precision=10**16
    n=int(value*precision)
    whole,frac=divmod(abs(n),precision)
    result=("-" if n<0 else "")+str(whole)
    if frac:result+="."+str(frac).zfill(16).rstrip("0")
    return {"expression":text.strip(),"result":result,"approximate":Fraction(n,precision)!=value}
