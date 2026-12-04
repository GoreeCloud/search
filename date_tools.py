"""Offline Gregorian calendar arithmetic with explicit ISO dates, no clock or timezone."""
import datetime as dt
import re

DATE=r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
DIFF=re.compile(r"days between ("+DATE+r") and ("+DATE+r")",re.ASCII|re.IGNORECASE)
ADD=re.compile(r"("+DATE+r") ([+-]) ([0-9]{1,5}) days?",re.ASCII|re.IGNORECASE)
def date_calculate(expression):
    if not isinstance(expression,str) or len(expression)>80:return None
    text=expression.strip()
    try:
        if m:=DIFF.fullmatch(text):
            a,b=map(dt.date.fromisoformat,m.groups())
            return {"expression":text,"result":str((b-a).days),"unit":"days"}
        if m:=ADD.fullmatch(text):
            a=dt.date.fromisoformat(m[1]);days=int(m[3])
            if days>36600:return None
            b=a+dt.timedelta(days=days if m[2]=="+" else -days)
            return {"expression":text,"result":b.isoformat(),"unit":"date"}
    except (ValueError,OverflowError):return None
    return None
