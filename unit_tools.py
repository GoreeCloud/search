"""Bounded, deterministic offline unit conversions. No currency or network."""
import re
from fractions import Fraction

# Base units: metre, gram, litre, second, byte, Celsius.
# Each entry: category, rational scale, rational offset in base units.
UNITS = {
    "mm": ("length","0.001","0"), "cm": ("length","0.01","0"),
    "m": ("length","1","0"), "km": ("length","1000","0"),
    "in": ("length","0.0254","0"), "ft": ("length","0.3048","0"),
    "yd": ("length","0.9144","0"), "mi": ("length","1609.344","0"),
    "mg": ("mass","0.001","0"), "g": ("mass","1","0"),
    "kg": ("mass","1000","0"), "oz": ("mass","28.349523125","0"),
    "lb": ("mass","453.59237","0"),
    "ml": ("volume","0.001","0"), "l": ("volume","1","0"),
    "us_gal": ("volume","3.785411784","0"), "us_cup": ("volume","0.2365882365","0"),
    "s": ("time","1","0"), "min": ("time","60","0"),
    "h": ("time","3600","0"), "d": ("time","86400","0"),
    "b": ("data","1","0"), "kb": ("data","1000","0"), "mb": ("data","1000000","0"),
    "gb": ("data","1000000000","0"), "kib": ("data","1024","0"),
    "mib": ("data","1048576","0"), "gib": ("data","1073741824","0"),
    "c": ("temperature","1","0"), "f": ("temperature","5/9","-160/9"),
    "k": ("temperature","1","-273.15"),
}
PATTERN=re.compile(r"\s*(-?[0-9]{1,12}(?:\.[0-9]{1,8})?)\s+([a-z_]{1,8})\s+(?:to|in)\s+([a-z_]{1,8})\s*\Z",re.ASCII|re.IGNORECASE)

def convert(expression):
    if not isinstance(expression,str) or len(expression)>80:return None
    match=PATTERN.fullmatch(expression)
    if not match:return None
    amount,source,target=match.groups()
    source,target=source.lower(),target.lower()
    a,b=UNITS.get(source),UNITS.get(target)
    if not a or not b or a[0]!=b[0]:return None
    base=Fraction(amount)*Fraction(a[1])+Fraction(a[2])
    if a[0]=="temperature" and base<Fraction("-273.15"):return None
    value=(base-Fraction(b[2]))/Fraction(b[1])
    scale=10**12
    n=int(value*scale)
    whole,rem=divmod(abs(n),scale)
    text=("-" if n<0 else "")+str(whole)
    if rem:text+="."+str(rem).zfill(12).rstrip("0")
    return {"expression":expression.strip(),"result":text,"unit":target,"approximate":Fraction(n,scale)!=value}

if __name__=="__main__":
    # Generate the browser table from the exact same reviewed constants.
    import json
    print('"use strict";\nwindow.localUnitDefinitions='+json.dumps(UNITS,separators=(",",":"))+';')
