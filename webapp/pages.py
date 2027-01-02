"""Write the pages. Everything that varies is escaped here, and only here.

Titles, excerpts, addresses and page text come from websites. They are put in
as text, never as markup. The only script is ``app.js``, which is the same for
everybody; the pages allow no other and work without it.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from hashlib import sha256
from html import escape
from pathlib import Path
from string import Template

from federation.answer import explain_silent
from federation.merge import Found
from federation.search import Findings
from library.records import Record
from library.websites import Saved
from webapp.habits import DAYS_NEEDED, WITHIN, Habit
from webapp.people import Person
from webapp.seen import RESULTS, WEBSITES
from webapp.websites import MAX_PAGES, Shown

HELP_ADDRESS = "https://github.com/GoreeCloud/search/issues"
SIGN_IN = "/sign-in/start"
SIGN_OUT = "/sign-in/out"
EVERYTHING, OWN = "everything", "own"

_STATIC = Path(__file__).with_name("static")


def _current(name: str) -> str:
    """Return an address that changes with the file, so that no browser shows new pages
    in the style it has kept from before."""
    return f"/{name}?v={sha256(_STATIC.joinpath(name).read_bytes()).hexdigest()[:12]}"


FILES = {_current(name): f"/{name}" for name in ("tokens.css", "search.css", "app.js")}
_LINKED = "\n".join(f'<script src="{address}" defer></script>' if file.endswith(".js")
                    else f'<link rel="stylesheet" href="{address}">'
                    for address, file in FILES.items())
_FRAME = Template("""<!doctype html>
<html lang="en" data-gc-theme="auto">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>$title</title>
<meta name="theme-color" content="#b9cdfb" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0a1022" media="(prefers-color-scheme: dark)">
<link rel="icon" href="/favicon.ico" sizes="32x32">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
""" + _LINKED + """
<link rel="search" href="/opensearch.xml" type="application/opensearchdescription+xml" title="GoreeCloud Search">
</head>
<body>
<a class="skip" href="#content">Skip to the content</a>
<header><div class="wide">
<a class="home" href="/"><img src="/icon.svg" alt="" width="36" height="36"><span><span class="org">GoreeCloud </span>Search</span></a>
$navigation</div></header>
<main id="content" tabindex="-1"><div class="$sky">
$above<div class="wide">
$top
</div></div>
<div class="wide">
$content
</div></main>
<footer><div class="wide soft">$footer</div></footer>
</body>
</html>
""")
def _artwork(name: str) -> str:
    return _STATIC.joinpath(name).read_text("utf-8")


# From GoreeCloud UI, except the last four, which are drawn here in the same way.
_GLYPHS = {
    "back": '<path d="m12 5-7 7 7 7M5 12h15"/>',
    "next": '<path d="M12 5l7 7-7 7M4 12h15"/>',
    "add": '<path d="M12 4v16M4 12h16"/>',
    "help": '<circle cx="12" cy="12" r="9"/>'
            '<path d="M9.5 9a2.6 2.6 0 0 1 5.2 0c0 2-2.7 2.3-2.7 4.5M12 17h.01"/>',
    "read": '<path d="M20 7v5h-5M4 17v-5h5M5 9a8 8 0 0 1 13-3l2 1M4 17l2 1a8 8 0 0 0 13-3"/>',
    "remove": '<path d="M4 7h16M9 7V4h6v3m3 0-1 14H7L6 7M10 11v6M14 11v6"/>',
    "saved": '<path d="M6 2h8l5 5v15H6zM14 2v5h5M9 12h7M9 16h7"/>',
    "waiting": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
    "failed": '<path d="M12 3 2 21h20L12 3zM12 9v5M12 18h.01"/>',
    "websites": '<rect x="3" y="4" width="18" height="16" rx="2"/>'
                '<path d="M3 8.5h18M14 8.5V16l-2-1.7L10 16V8.5"/>',
    "out": '<path d="M13 4H6a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h7M10 12h11m-4-4 4 4-4 4"/>',
    "stop": '<circle cx="12" cy="12" r="9"/><path d="M8.7 8.7h6.6v6.6H8.7z"/>',
    "reading": '<path d="M18 9V7l-5-5H5v19h6M13 2v5h5M8 11h4"/>'
               '<circle cx="15.5" cy="15.5" r="3.5"/><path d="m18.2 18.2 3.3 3.3"/>'}


def _glyph(name: str) -> str:
    return (f'<svg class="glyph" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
            f"{_GLYPHS[name]}</svg>")


_NAVIGATION = Template(f"""<nav aria-label="Pages">$websites<a href="/help">{_glyph("help")}Help</a>
<a href="$sign_out">{_glyph("out")}Sign out</a></nav>
""")


# How people know the engines. The command shows the names that the settings use.
_ENGINES = {"bing": "Bing", "brave": "Brave", "duckduckgo": "DuckDuckGo", "google": "Google",
            "google cse": "Google", "mwmbl": "Mwmbl", "startpage": "Startpage", "wikipedia": "Wikipedia",
            "yahoo": "Yahoo"}


def _engine(name: str) -> str:
    return _text(_ENGINES.get(name, name))


def _text(value: str) -> str:
    """Show any text as one harmless run; control characters become spaces."""
    return escape("".join(char if char.isprintable() else " " for char in value))


def _page(title: str, content: str, person: Person | None, *, top: str = "",
          first: bool = False, sky: tuple[str, str] | None = None) -> bytes:
    """``top`` stands in the sky at the top; on the ``first`` page, the sky is all there is.
    ``sky`` is another kind of sky: its name and its drawing."""
    kind, drawing = sky or (("first", _START) if first else ("", _SKY))
    navigation = _NAVIGATION.substitute(
        sign_out=SIGN_OUT, websites=f'<a href="/websites">{_glyph("websites")}My websites</a>\n'
        if person.websites else "") if person else ""
    footer = (f"Signed in as {_text(person.name)}. " if person else "") + (
        "Search keeps no history of what you look for.")
    return _FRAME.substitute(title=f"{_text(title)} \u2013 GoreeCloud Search",
                             navigation=navigation, content=content, top=top,
                             sky=f"sky {kind}".strip(), above=drawing, footer=footer).encode("utf-8")


_WELCOME = Template(_FRAME.template[:_FRAME.template.index("<a class=\"skip\"")] + """\
<main class="welcome" id="content">
$artwork<div>
<div class="name"><img src="/icon.svg" alt="" width="56" height="56"><h1>GoreeCloud Search</h1></div>
<p class="lead">$lead</p>
<p><a class="button primary" href="$address">Sign in</a></p>
<p class="soft">You sign in with your GoreeCloud account on the next page. Search keeps no history of
what you look for.</p>
</div>
</main>
</body>
</html>
""")
_ARTWORK, _SKY, _START = map(_artwork, ("sign-in.svg", "sky.svg", "start.svg"))
_GATHERED, _NOTHING = map(_artwork, ("gathered.svg", "nothing.svg"))
_APART = _artwork("apart.svg")
_WORDS, _KEPT, _QUOTED = map(_artwork, ("words.svg", "kept.svg", "quoted.svg"))
_INTRODUCTION = Template(_FRAME.template[:_FRAME.template.index("<header>")] + """\
<main class="welcome introduction" id="content" tabindex="-1">
$artwork<div>
<div class="progress"><span class="stars-joined" aria-hidden="true">$stars</span>
<p class="soft">Step $number of $many</p></div>
<h1>$heading</h1>
$content
<div class="actions">$onward</div>
</div>
</main>
</body>
</html>
""")


def sign_in(address: str, *, searching: bool) -> bytes:
    """What people see before they sign in. ``address`` is where the button leads."""
    lead = ("Sign in, and the results of your search open right away." if searching
            else "Search the web and the pages you keep.")
    return _WELCOME.substitute(title="Sign in \u2013 GoreeCloud Search", artwork=_ARTWORK,
                               lead=lead, address=_text(address)).encode("utf-8")


def _form(query: str, where: str, person: Person | None, service: str | None, *,
          focus: bool = False, more: str = "") -> str:
    choice = more
    if service and person and person.web and person.readable:
        def option(value: str, label: str) -> str:
            checked = " checked" if value == where else ""
            return (f'<label><input type="radio" name="where" value="{value}"{checked}>'
                    f"{label}</label>")
        choice = ('<fieldset><legend class="hidden">Where to search</legend>'
                  + option(EVERYTHING, "The web and my pages")
                  + option(OWN, "Only my pages") + "</fieldset>")
    return (f"""<form class="search" method="post" action="/" role="search">
<div class="box"><label class="hidden" for="q">Search for</label>
<input id="q" name="q" type="search" value="{_text(query)}" maxlength="512" required
 autocomplete="off" autocapitalize="none" enterkeyhint="search" placeholder="Search for\u2026"\
{' autofocus' if focus else ''}>
<button type="submit">Search</button></div>
{choice}</form>""")


def start(person: Person, service: str | None) -> bytes:
    """The first page, which also says what happens to the words."""
    if service and person.web:
        told = (f"To search the web, your words go to {_text(service)}, which passes them to"
                " search engines such as Google and Yahoo. They see that server, not you.")
        if person.readable:
            told += " \u201cOnly my pages\u201d sends nothing anywhere."
    else:
        told = "You search saved pages only. Your words are sent nowhere."
    return _page("Search", "", person, first=True, top=f"""<h1>What are you looking for?</h1>
{_form('', EVERYTHING, person, service, focus=True)}
<p class="soft">{told}</p>""")


def _steps(person: Person, service: str | None) -> list[tuple[str, str, str]]:
    """The introduction for what this person may do: artwork, headings, what is below them."""
    web = service if person.web else None
    both = web and person.readable
    if web:
        about = (f"""<p>Search the web{' and the pages you keep, in one list' if both else ''}.</p>
<p>Your words go to {_text(web)}, which passes them to search engines such as Google and
Yahoo. They see that server, not you. Search itself keeps no history.</p>""")
    else:
        about = """<p>Find things in the pages that are saved for you.</p>
<p>Your words are sent nowhere, and Search keeps no history.</p>"""
    steps = [(_WORDS if web else _ARTWORK, "Welcome to Search", about)]
    alone = ("choose \u201cOnly my pages\u201d below the search box. That sends nothing anywhere"
             if both else "use the search box")
    if person.websites:
        steps.append((_KEPT, "Keep what you need often", f"""<p>Is there a manual or a blog you look things
up in? Enter its address under <a href="/websites">My websites</a>, and Search saves its text for
you.</p>
<p>To search only what is saved, {alone}. It works even when the website is offline.</p>"""))
    elif both:
        steps.append((_KEPT, "Search only your own pages",
                      f"<p>To search only what is saved, {alone}.</p>"))
    steps.append((_QUOTED, "Try it", f"""<p>Put words in <kbd>"quotation marks"</kbd> to keep them together, and
write <kbd>-word</kbd> to leave a word out.</p>
{_form('', EVERYTHING, person, service, focus=True)}"""))
    return steps


def introduction(person: Person, service: str | None, number: int) -> bytes | None:
    """One step of the introduction, or ``None`` when there are fewer."""
    steps = _steps(person, service)
    if number > len(steps):
        return None
    artwork, heading, content = steps[number - 1]
    many, is_last = len(steps), number == len(steps)
    onward = "" if is_last else (
        f'<a class="button primary" href="/introduction/{number + 1}">Next{_glyph("next")}</a>')
    back = (f'<a class="button" href="/introduction/{number - 1}">{_glyph("back")}Back</a>'
            if number > 1 else "")
    leave = f"""<form method="post" action="/introduction/done"><button class="quiet" type="submit">\
{'Close the introduction' if is_last else 'Skip'}</button></form>"""
    return _INTRODUCTION.substitute(
        title=f"{heading}, step {number} of {many} \u2013 GoreeCloud Search", artwork=artwork,
        stars="".join(f'<span{" class=\"reached\"" if step <= number else ""}></span>'
                      for step in range(1, many + 1)),
        number=number, many=many, heading=heading, content=content,
        onward=f"{onward}{back}{leave}").encode("utf-8")


def _tip(name: str, text: str, back: str) -> str:
    """A hint next to what it is about, until the person closes it."""
    return f"""<aside class="note tip" aria-label="Tip"><p><strong>Tip:</strong> {text}</p>
<form method="post" action="/introduction/tip"><input type="hidden" name="name" value="{name}">
<input type="hidden" name="back" value="{escape(back)}">
<button class="quiet" type="submit" aria-label="Got it, close this tip">Got it</button></form></aside>
"""


def _collection(person: Person, name: str) -> str:
    return "my websites" if name == person.websites else _text(name)


def _result(person: Person, found: Found, address: str) -> str:
    title = _text(found.title) or "(no title)"
    shown = _text(found.url.partition("://")[2])
    sources = "".join(
        f'<a href="/pages/{escape(source.name)}/{source.document}">My page in '
        f"{_collection(person, source.name)}</a>" if source.kind == "collection"
        else f"<span>Web: {_engine(source.name)}</span>" for source in found.sources)
    published = (f' <span class="soft">\u00b7 {_text(found.published_at[:10])}</span>'
                 if found.published_at else "")
    return f"""<li><h2><a href="{escape(address)}" rel="noopener noreferrer">{title}</a></h2>
<p class="address"><bdi dir="ltr">{shown}</bdi>{published}</p>
<p>{_text(found.excerpt)}</p>
<p class="sources">{sources}</p></li>"""


def results(person: Person, service: str | None, query: str, where: str, page: int,
            findings: Findings, *, tip_at: str | None = None,
            opened_at: str | None = None) -> bytes:
    """The list. ``tip_at`` is its own address, to show the tip there. With
    ``opened_at``, links lead through Search so that it can count them."""
    notes, quiet = [], ""
    if findings.web_failure:
        notes.append("<strong>The web could not be searched.</strong> "
                     "These are your own pages. Try again in a moment.")
    elif findings.silent:
        names = tuple(_ENGINES.get(name, name) for name in findings.silent)
        named = ", ".join(map(_text, explain_silent(names, findings.reasons)))
        quiet = (f'<p class="soft" role="status">Did not answer: {named}. '
                 "The list may be shorter.</p>")
    if findings.unread:
        unread = ", ".join(_collection(person, name) for name in findings.unread)
        notes.append(f"<strong>Not searched:</strong> {unread} cannot be read now.")
    count = len(findings.results)
    heading = (f"{count} result{'' if count == 1 else 's'}" + (f", page {page}" if page > 1 else "")
               if count else "Nothing found")
    tip = _tip(RESULTS, "The labels below a result say where it was found."
               + (" \u201cMy page\u201d opens the text that Search saved." if person.readable else "")
               + " After you open a result, go back in your browser to return to this list.",
               tip_at) if tip_at and count else ""
    # The lens gathers its stars on the first list only. On the next ones, they are joined already.
    sky = (("nothing", _NOTHING) if not count else
           ("gathered", _GATHERED.replace('class="gather"', 'class="gather moves"') if page == 1 else _GATHERED))
    more = ""
    if findings.next_page:
        more = f"""<form method="post" action="/">
<input type="hidden" name="q" value="{_text(query)}">
<input type="hidden" name="where" value="{escape(where)}">
<input type="hidden" name="page" value="{findings.next_page}">
<button class="quiet" type="submit">More results</button></form>"""
    found_here = "".join(
        _result(person, found, f"{opened_at}/{number}" if opened_at else found.url)
        for number, found in enumerate(findings.results, 1))
    listed = (f'<ol class="results">{found_here}</ol>' if count
              else "<p>Check the spelling, or use fewer or more general words.</p>")
    return _page("Results", f"""<section aria-labelledby="found"><h1 id="found"{' class="soft"' if count else ""}>{heading}</h1>
{''.join(f'<p class="note" role="status">{note}</p>' for note in notes)}
{quiet}{tip}{listed}
{more}</section>""", person, top=_form(query, where, person, service), sky=sky)


def document(person: Person, collection: str, record: Record) -> bytes:
    address = escape(record.url)
    text = "\n".join(map(_text, record.text.splitlines()))
    return _page(record.title or "Saved page", f"""<article>
<dl><dt>Address</dt><dd><a href="{address}" rel="noopener noreferrer">{address}</a></dd>
<dt>Saved</dt><dd>{_text(record.fetched_at.replace('T', ' ')[:16])} UTC</dd>
<dt>Kept in</dt><dd>{_collection(person, collection)}</dd></dl>
<p class="soft">This is the saved text of the page, not its current state.</p>
<div class="text">{text}</div></article>""", person,
                 top=f"<h1>{_text(record.title) or '(no title)'}</h1>")


_ABOUT_WEBSITES = """<section><h2>My websites</h2><p>Search can keep a copy of websites you
choose. Another program on this server reads them, slowly and only where the website allows it.
The website sees the server, not you. A copy stays as it was until you choose \u201cRead
again\u201d.</p></section>
"""
_FAILURES = (
    ("robots_disallowed", "The website does not allow programs to read this."),
    ("robots_unavailable", "The website could not be reached. Check the address."),
    ("http_error", "The website has no such page, or does not let programs in."),
    ("no_text", "Search found no text. Some websites only show it to a browser."),
    ("redirect_host_out_of_scope", "The website sends visitors to another address. "
                                   "Add that address instead."),
    ("body_too_large", "The page is too large for Search to save."))


def _date(moment: str) -> str:
    day = datetime.fromisoformat(moment)
    return f'<time datetime="{escape(moment)}">{day:%b} {day.day}, {day.year}</time>'


def _state(shown: Shown, *, link: bool = True) -> str:
    """Say in one line how a website stands."""
    site, crawl = shown.website, shown.crawl
    saved = f"{site.pages} page{'' if site.pages == 1 else 's'} saved"
    if site.pages:
        saved = f'<a href="/websites/{site.id}">{saved}</a>' if link else saved
        saved += f", read {_date(site.read_at)}"
    if crawl is None:
        return saved
    if crawl.ended_at is None:
        now = ("Stopping" if crawl.cancel_requested else "Waiting to be read"
               if crawl.state == "waiting" else f"Being read, {crawl.pages} so far")
        return f"<strong>{now}</strong>" + (f" \u00b7 {saved}" if site.pages else "")
    if crawl.state == "failed":
        # What happened most often is the reason, not what happened once on the way.
        often, why = max(((crawl.outcomes.get(reason, 0), text) for reason, text in _FAILURES),
                         key=lambda each: each[0])
        why = why if often else "The website could not be read. Try again later."
        return f'<strong class="wrong">{why}</strong>' + (
            f" \u00b7 {saved}" if site.pages else "")
    if crawl.state == "cancelled":
        return f"{saved} \u00b7 stopped before the end"
    if crawl.reason == "page_budget":
        return f"{saved} \u00b7 the limit of {MAX_PAGES} pages for one website was reached"
    return saved


def _button(action: str, label: str, shown: Shown) -> str:
    name = _text(shown.website.choice.name)
    return (f'<form method="post" action="/websites/{action}">'
            f'<input type="hidden" name="id" value="{shown.website.id}">'
            f'<button class="quiet" type="submit" aria-label="{label}: {name}" title="{label}">'
            f"{_glyph(action)}<span>{label}</span></button></form>")


def _standing(shown: Shown) -> str:
    """Name the glyph for how a website stands. The words next to it say the same."""
    if shown.is_busy:
        return "waiting" if shown.crawl.state == "waiting" else "reading"
    return "failed" if shown.crawl and shown.crawl.state == "failed" else "saved"


def _website(shown: Shown, can_read: bool, added: Mapping[str, str]) -> str:
    choice = shown.website.choice
    if shown.is_busy:
        buttons = "" if shown.crawl.cancel_requested else _button("stop", "Stop", shown)
    else:
        buttons = ((_button("read", "Read again", shown) if can_read else "")
                   + _button("remove", "Remove", shown))
    by_itself = (' \u00b7 <span class="soft">added by itself</span>'
                 if choice.name.rstrip("/") in added else "")
    standing = _standing(shown)
    return f"""<li><span class="standing {standing}">{_glyph(standing)}</span>
<div><h3><a href="{escape(choice.start)}" rel="noopener noreferrer">\
<bdi dir="ltr">{_text(choice.name.rstrip('/'))}</bdi></a></h3>
<p>{_state(shown)}{by_itself}</p></div>
<div class="actions">{buttons}</div></li>"""


def websites(person: Person, chosen: list[Shown], can_read: bool, typed: str = "",
             wrong: str = "", *, tip: bool = False, habit: Habit | None = None) -> bytes:
    """The websites a person keeps, and a form to add one."""
    hint = _tip(WEBSITES, "Reading a website takes a few minutes, one page after another. You can"
                " leave this page meanwhile. \u201cRead again\u201d later brings a copy up to date.",
                "/websites") if tip and can_read else ""
    error = (f'<p id="wrong" class="note bad" role="alert"><strong>This did not work.</strong> '
             f"{_text(wrong)}</p>" if wrong else "")
    form = f"""<form class="search" method="post" action="/websites/add">
<label for="address">Address of a website</label>
<div class="box"><input id="address" name="address" type="text" inputmode="url"
 value="{_text(typed)}" maxlength="2000" required autocomplete="off" autocapitalize="none"
 spellcheck="false" aria-describedby="{'wrong ' if wrong else ''}about"\
{' aria-invalid="true"' if wrong else ''}>
<button type="submit">{_glyph("add")}Add</button></div>
<p id="about" class="soft">Search saves the page you enter and the pages below it, {MAX_PAGES} at
most. For a whole website, enter its front page. Add only websites that you may copy for
yourself.</p></form>""" if can_read else (
        '<p class="note" role="status">Reading websites is turned off on this server.</p>')
    again = (f'<a class="button quiet" href="/websites">{_glyph("read")}Check again</a>'
             if any(shown.is_busy for shown in chosen) else "")
    added = habit.added if habit else {}
    listed = "<p>There are none yet.</p>" if not chosen else (
        f'<ul class="results sites">{"".join(_website(each, can_read, added) for each in chosen)}</ul>')
    automatic = "" if habit is None else (
        '<p>Search adds websites that you open often. <a href="/automatic">See or change this</a>.'
        "</p>" if habit.on else
        '<p>Search can also add websites that you open often, by itself. <a href="/automatic">'
        "See how it works</a>.</p>")
    return _page("My websites", f"""{hint}<section aria-labelledby="kept"><div class="titled"><h2 id="kept">Kept for you</h2>{again}</div>
{listed}</section>
{automatic}""", person, top=f"""<h1>My websites</h1>
<p>Search keeps a copy of the websites you choose. Search them with \u201cOnly my pages\u201d,
without Google and even when they are offline.</p>
{error}{form}""")


def website(person: Person, shown: Shown, saved: list[Saved]) -> bytes:
    """The saved pages of one website."""
    name = _text(shown.website.choice.name.rstrip("/"))
    listed = "".join(
        f'<li><a href="/pages/{escape(person.websites)}/{page.id}">'
        f"{_text(page.title) or '(no title)'}</a>"
        f'<br><span class="address"><bdi dir="ltr">{_text(page.url.partition("://")[2])}</bdi>'
        "</span></li>" for page in saved)
    return _page(name, f"""<ul class="pages">{listed}</ul>
<p><a class="button quiet" href="/websites">{_glyph("back")}Back to my websites</a></p>""", person,
                 top=f"<h1>{name}</h1>\n<p>{_state(shown, link=False)}</p>")


def removal(person: Person, shown: Shown, *, stays_out: bool = False) -> bytes:
    """Ask before anything is deleted."""
    site = shown.website
    name = _text(site.choice.name.rstrip("/"))
    many = f"its {site.pages} saved pages" if site.pages != 1 else "its saved page"
    later = " Search will not add it by itself again." if stays_out else ""
    return _page("Remove a website", f"""<p><strong>{name}</strong></p>
<p>Search deletes {many} for good. This cannot be undone, but you can add the website again. The
website itself stays as it is.{later}</p>
<form method="post" action="/websites/remove"><input type="hidden" name="id" value="{site.id}">
<input type="hidden" name="sure" value="yes">
<div class="actions"><button type="submit">Remove</button>
<a class="button quiet" href="/websites">Keep it</a></div></form>""", person,
                 top="<h1>Remove this website?</h1>")


def _day(day: str) -> str:
    moment = date.fromisoformat(day)
    return f'<time datetime="{day}">{moment:%b} {moment.day}</time>'


_AUTOMATIC = f"""<h1>Websites you open often</h1>
<p>Search can keep a copy of websites you use a lot, without being asked each time. A website that
you open on {DAYS_NEEDED} different days within {WITHIN.days} days is added to
<a href="/websites">My websites</a>.</p>
"""
_LIMITS = """<section><h2>What is remembered</h2>
<p>Only the names of websites and the days on which you opened them. No addresses of pages, no
times, and never the words you search for. Only you see it here.</p></section>
<section><h2>What is left out</h2>
<p>Banks, health, mail, shopping, dating and adult websites, and websites that need a sign-in or are
far too large, such as YouTube. Search goes by their names, so it can miss one. Remove it, and it
does not come back.</p></section>
"""


def automatic(person: Person, habit: Habit) -> bytes:
    """What Search has learned, and every way to change it."""
    def button(action: str, label: str, kind: str = ' class="quiet"', extra: str = "") -> str:
        return (f'<form method="post" action="/automatic/{action}">{extra}'
                f'<button{kind} type="submit">{label}</button></form>')

    if not habit.on:
        return _page("Websites you open often", f"""<p>This is <strong>off</strong>, and nothing is remembered.</p>
<div class="actions">{button('on', 'Turn on', '')}</div>
{_LIMITS}""", person, top=_AUTOMATIC)
    source = (f"The Firefox add-on counts what you visit. It last reported on {_day(habit.add_on)}."
              if habit.add_on else
              "Without the Firefox add-on, only websites that you open from results here count.")
    added = "".join(f"<li>{_text(name)}, added {_day(day)}</li>"
                    for name, day in sorted(habit.added.items()))
    counted = "".join(f"<li>{_text(name)}, {len(days)} of {DAYS_NEEDED} days</li>"
                      for name, days in sorted(habit.visits.items()) if name not in habit.added)
    unwanted = "".join(
        f"<li>{_text(name)} " + button("allow", "Allow again", extra=(
            f'<input type="hidden" name="name" value="{_text(name)}">')) + "</li>"
        for name in sorted(habit.never))
    return _page("Websites you open often", f"""<p>This is <strong>on</strong>. {source}</p>
<section><h2>Added by itself</h2>
{f'<ul class="pages">{added}</ul>' if added else '<p>Nothing yet.</p>'}</section>
<section><h2>Being counted</h2>
{f'<ul class="pages">{counted}</ul>' if counted else '<p>Nothing yet.</p>'}</section>
{f'<section><h2>Never added again</h2><ul class="pages">{unwanted}</ul></section>' if unwanted
 else ''}
<div class="actions">{button('clear', 'Forget what was counted')}{button('off', 'Turn off')}</div>
<p class="soft">Turning it off also forgets what was counted. Websites that were added stay.</p>
{_LIMITS}""", person, top=_AUTOMATIC)


def explain(person: Person, service: str | None, *, guided: bool = False) -> bytes:
    collections = ", ".join(_collection(person, name) for name in person.readable) or "none"
    about = _ABOUT_WEBSITES if person.websites else ""
    web = (f"yes, through {_text(service)}" if service and person.web else "no")
    again = """<section><h2>Introduction and tips</h2>
<p>Search remembers which of them you have seen.</p>
<form method="post" action="/introduction/again"><button class="quiet" type="submit">Show them
again</button></form></section>
""" if guided else ""
    return _page("Help", f"""<section><h2>Finding things</h2><p>All words must appear in your own pages, except small ones like
\u201chow\u201d and \u201cthe\u201d. Use
<kbd>"quotation marks"</kbd> to keep words together and <kbd>-word</kbd> to leave a word out.</p>
<p>Every result shows where it was found. \u201cMy page\u201d opens the text that Search
saved.</p></section>
{about}<section><h2>Your privacy</h2><p>Searching the web sends your words to a server that passes
them to search engines. They see that server, not you. Nothing about your own pages is sent.
\u201cOnly my pages\u201d sends nothing. Search keeps no history and no log of your words. So that
you can go back, it remembers your results for an hour at most, in memory only and only for
you. Names of websites that you open are remembered only if you turn that on in
\u201cMy websites\u201d.</p></section>
<section><h2>What you may search</h2><dl><dt>My pages</dt><dd>{collections}</dd>
<dt>The web</dt><dd>{web}</dd></dl></section>
{again}<section><h2>Something is wrong</h2><p>Report a problem at
<a href="{HELP_ADDRESS}" rel="noopener noreferrer">the project page</a>. It is public, so leave out
names, searches and anything else that is private.</p></section>""", person, top="<h1>Help</h1>")


def problem(heading: str, message: str, person: Person | None = None) -> bytes:
    back = '<p><a class="button primary" href="/">Back to the search</a></p>' if person else (
        f'<p><a href="{SIGN_OUT}">Sign out and use another account</a></p>')
    return _page(heading, f'<p class="note bad" role="alert">{_text(message)}</p>{back}', person,
                 top=f"<h1>{_text(heading)}</h1>")


def offline() -> bytes:
    """What a device shows when Search cannot be reached. The same for everybody.

    ``worker.js`` keeps the parts between ``if`` and ``end`` that apply, and puts in what
    was looked for, or the address that did not open. Parts are never inside each other.
    """
    def when(name: str, text: str) -> str:
        return f"<!--if {name}-->{text}<!--end-->"

    own = f'<input type="hidden" name="where" value="{OWN}">'
    before, after = _form("%WORDS%", EVERYTHING, None, None, more="\0").split("\0")
    return _page("Not connected", "", None, sky=("apart", _APART), top="".join((
        when("offline", "<h1>You are offline</h1>"),
        when("silent", "<h1>Search does not answer</h1>"
             "<p>Your connection may be interrupted, or the server is starting again.</p>"),
        when("search", "<p>Your words are still here. Search again when you are connected.</p>"
             + before), when("own", own), when("search", after),
        when("own", '<p class="soft">This looks in your own pages only.</p>'),
        when("page", "<p>This page opens by itself when Search can be reached again.</p>"
             '<p><a class="button primary" id="again" href="%ADDRESS%">Try again</a></p>'),
        when("change", "<p>What you just did may not have been saved. Look again when you are "
             'connected.</p><p><a class="button primary" href="/">Back to the search</a></p>'))))
