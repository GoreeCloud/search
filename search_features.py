"""Pure, local search helpers. No network, persistence or arbitrary evaluation."""
import re
import unicodedata
from decimal import Decimal, localcontext, DecimalException, ROUND_DOWN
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

CALC=re.compile(r"\s*(-?\d{1,12}(?:\.\d{1,8})?)\s*([+*/-])\s*(-?\d{1,12}(?:\.\d{1,8})?)\s*\Z")
def calculate(text):
    """One bounded decimal binary operation; no eval, variables or executable syntax."""
    if not isinstance(text,str) or len(text)>80:return None
    m=CALC.fullmatch(text)
    if not m:return None
    try:
        with localcontext() as ctx:
            ctx.prec=64
            a,b=Decimal(m[1]),Decimal(m[3])
            if m[2]=="+":v=a+b
            elif m[2]=="-":v=a-b
            elif m[2]=="*":v=a*b
            else:v=a/b
            if not v.is_finite():return None
            # Match browser semantics: truncate at 16 fractional digits, indicate approximation.
            with localcontext() as output_ctx:
                output_ctx.prec=64
                clipped=v.quantize(Decimal("0.0000000000000001"),rounding=ROUND_DOWN)
                if not clipped:clipped=abs(clipped)
                return {"expression":text.strip(),"result":format(clipped.normalize(),"f"),"approximate":clipped!=v}
    except DecimalException:return None
