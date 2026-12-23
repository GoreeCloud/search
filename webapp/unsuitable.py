"""Decide by its name alone whether a website may be added without being asked for.

A name does not say everything, so this errs on the side of leaving out. People
can still add any public website themselves.
"""
from __future__ import annotations

import re

from crawling.urls import UrlRejected, parse_url

# Compared with the main part of a name: "amazon" also stands for amazon.co.uk.
_PRIVATE = frozenset("""
ally americanexpress amex bankofamerica capitalone cash cashapp chase chime citi citibank coinbase
creditkarma discover equifax experian fidelity hrblock intuit irs navyfederal paypal pnc robinhood
schwab ssa transunion truist turbotax usaa usbank vanguard venmo wellsfargo zellepay
23andme aetna anthem betterhelp bcbs cigna cvs goodrx healthcare humana kaiserpermanente labcorp
mayoclinic medicare mychart plannedparenthood questdiagnostics uhc walgreens webmd zocdoc
aliexpress amazon bestbuy costco craigslist ebay etsy homedepot lowes shein target temu walmart
wayfair
bumble chaturbate grindr hinge match okcupid onlyfans pornhub redtube stripchat tinder xhamster
xnxx xvideos youporn
""".split())
# A copy of a hundred pages is of no use: they need a sign-in, or are far too large.
_PLATFORMS = frozenset("""
anthropic apple archive bing chatgpt claude discord disneyplus dropbox duckduckgo facebook fastmail
github gitlab gmail google hulu icloud instagram linkedin live messenger microsoft microsoftonline
mozilla netflix notion office openai outlook pinterest primevideo proton reddit sharepoint slack
snapchat spotify startpage telegram threads tiktok tumblr twitch twitter vimeo whatsapp wikipedia x
yahoo youtube zoom
""".split())
_ENDINGS = frozenset("""
adult bank casino clinic creditcard dating dental dentist doctor health healthcare hospital
insurance loan loans mortgage pharmacy porn sex sexy shop shopping store tax xxx
""".split())
# Anywhere in a name, and only as a word of its own.
_PARTS = re.compile("bank|casino|clinic|credit|dental|dentist|doctor|escort|health|hospital|insur"
                    "|loan|medic|mortgage|mychart|patient|payroll|pharma|porn|rehab|therap|webmail|xxx")
_WORDS = frozenset("""
account accounts auth bet cart checkout dating divorce id identity login mail my pay payment
payments portal secure sex sexy shop shopping signin sso store tax taxes
""".split())
_SECOND_LEVEL = frozenset(("ac", "co", "com", "edu", "gov", "net", "org"))


def owner(host: str) -> str:
    """Return ``example.org`` for ``news.example.org``, and ``example.co.uk``."""
    labels = host.split(".")
    shared = len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL
    return ".".join(labels[-3 if shared else -2:])


def site_name(host: str, own: str) -> str | None:
    """Return the name to remember for ``host``, or ``None`` if it must not be.

    ``own`` is the host of this page: other services of its owner are left out.
    """
    try:
        found = parse_url(f"https://{host}/").host
    except UrlRejected:
        return None
    if found != host.lower():  # It was more than a host.
        return None
    name = found.removeprefix("www.")
    labels = name.split(".")
    if len(labels) < 2 or owner(name) == owner(own):
        return None
    if labels[-1] in _ENDINGS or _PARTS.search(name) \
            or owner(name).partition(".")[0] in _PRIVATE | _PLATFORMS:
        return None
    if _WORDS.intersection(re.split(r"[.-]", name.rpartition(".")[0])):
        return None
    return name
