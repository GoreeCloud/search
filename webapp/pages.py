"""Write the pages. Everything that varies is escaped here, and only here.

Titles, excerpts, addresses and page text come from websites. They are put in
as text, never as markup, and the pages allow no script at all.
"""
from __future__ import annotations

from html import escape
from string import Template

from federation.merge import Found
from federation.search import Findings
from library.records import Record
from webapp.people import Person

HELP_ADDRESS = "https://github.com/GoreeCloud/search/issues"
SIGN_OUT = "/outpost.goauthentik.io/sign_out"
EVERYTHING, OWN = "everything", "own"

_FRAME = Template("""<!doctype html>
<html lang="en" data-gc-theme="auto">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>$title</title>
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/tokens.css">
<link rel="stylesheet" href="/search.css">
</head>
<body>
<a class="skip" href="#content">Skip to the content</a>
<header><div class="wide">
<a class="home" href="/"><img src="/icon.svg" alt="" width="32" height="32">GoreeCloud Search</a>
$navigation</div></header>
<main id="content" tabindex="-1"><div class="wide">
$content
</div></main>
<footer><div class="wide soft">$footer</div></footer>
</body>
</html>
""")
_NAVIGATION = Template("""<nav aria-label="Pages"><a href="/help">Help</a>
<a href="$sign_out">Sign out</a></nav>
""")


def _text(value: str) -> str:
    """Show any text as one harmless run; control characters become spaces."""
    return escape("".join(char if char.isprintable() else " " for char in value))


def _page(title: str, content: str, person: Person | None) -> bytes:
    navigation = _NAVIGATION.substitute(sign_out=SIGN_OUT) if person else ""
    footer = (f"Signed in as {_text(person.name)}. " if person else "") + (
        "Search keeps no history of what you look for.")
    return _FRAME.substitute(title=f"{_text(title)} \u2013 GoreeCloud Search",
                             navigation=navigation, content=content,
                             footer=footer).encode("utf-8")


def _form(query: str, where: str, person: Person, service: str | None, *,
          focus: bool = False) -> str:
    choice = ""
    if service and person.web and person.collections:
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
                " search engines such as Google. They see that server, not you.")
        if person.collections:
            told += " \u201cOnly my pages\u201d sends nothing anywhere."
    else:
        told = "You search saved pages only. Your words are sent nowhere."
    return _page("Search", f"""<div class="start"><h1>What are you looking for?</h1>
{_form('', EVERYTHING, person, service, focus=True)}
<p class="soft">{told}</p></div>""", person)


def _result(found: Found) -> str:
    title = _text(found.title) or "(no title)"
    shown = _text(found.url.partition("://")[2])
    sources = "".join(
        f'<a href="/pages/{escape(source.name)}/{source.document}">My page in '
        f"{_text(source.name)}</a>" if source.kind == "collection"
        else f"<span>Web: {_text(source.name)}</span>" for source in found.sources)
    published = (f' <span class="soft">\u00b7 {_text(found.published_at[:10])}</span>'
                 if found.published_at else "")
    return f"""<li><h2><a href="{escape(found.url)}" rel="noopener noreferrer">{title}</a></h2>
<p class="address"><bdi dir="ltr">{shown}</bdi>{published}</p>
<p>{_text(found.excerpt)}</p>
<p class="sources">{sources}</p></li>"""


def results(person: Person, service: str | None, query: str, where: str, page: int,
            findings: Findings) -> bytes:
    notes, quiet = [], ""
    if findings.web_failure:
        notes.append("<strong>The web could not be searched.</strong> "
                     "These are your own pages. Try again in a moment.")
    elif findings.silent:
        quiet = (f'<p class="soft" role="status">Did not answer: '
                 f"{', '.join(map(_text, findings.silent))}. The list may be shorter.</p>")
    if findings.unread:
        notes.append(f"<strong>Not searched:</strong> "
                     f"{', '.join(map(_text, findings.unread))} cannot be read now.")
    count = len(findings.results)
    heading = (f"{count} result{'' if count == 1 else 's'}" + (f", page {page}" if page > 1 else "")
               if count else "Nothing found")
    more = ""
    if findings.next_page:
        more = f"""<form method="post" action="/">
<input type="hidden" name="q" value="{_text(query)}">
<input type="hidden" name="where" value="{escape(where)}">
<input type="hidden" name="page" value="{findings.next_page}">
<button class="quiet" type="submit">More results</button></form>"""
    listed = (f'<ol class="results">{"".join(map(_result, findings.results))}</ol>' if count
              else "<p>Check the spelling, or use fewer or more general words.</p>")
    return _page("Results", f"""{_form(query, where, person, service)}
<section aria-labelledby="found"><h1 id="found" class="soft">{heading}</h1>
{''.join(f'<p class="note" role="status">{note}</p>' for note in notes)}
{quiet}{listed}
{more}</section>""", person)


def document(person: Person, collection: str, record: Record) -> bytes:
    address = escape(record.url)
    text = "\n".join(map(_text, record.text.splitlines()))
    return _page(record.title or "Saved page", f"""<article>
<h1>{_text(record.title) or '(no title)'}</h1>
<dl><dt>Address</dt><dd><a href="{address}" rel="noopener noreferrer">{address}</a></dd>
<dt>Saved</dt><dd>{_text(record.fetched_at.replace('T', ' ')[:16])} UTC</dd>
<dt>Collection</dt><dd>{_text(collection)}</dd></dl>
<p class="soft">This is the saved text of the page, not its current state.</p>
<div class="text">{text}</div></article>""", person)


def explain(person: Person, service: str | None) -> bytes:
    collections = ", ".join(map(_text, person.collections)) or "none"
    web = (f"yes, through {_text(service)}" if service and person.web else "no")
    return _page("Help", f"""<h1>Help</h1>
<section><h2>Finding things</h2><p>All words must appear in your own pages. Use
<kbd>"quotation marks"</kbd> to keep words together and <kbd>-word</kbd> to leave a word out.</p>
<p>Every result shows where it was found. \u201cMy page\u201d opens the text that Search
saved.</p></section>
<section><h2>Your privacy</h2><p>Searching the web sends your words to a server that passes them
to search engines. They see that server, not you. Nothing about your own pages is sent.
\u201cOnly my pages\u201d sends nothing. Search keeps no history and no log of your words, but
your browser may remember them.</p></section>
<section><h2>What you may search</h2><dl><dt>My pages</dt><dd>{collections}</dd>
<dt>The web</dt><dd>{web}</dd></dl></section>
<section><h2>Something is wrong</h2><p>Report a problem at
<a href="{HELP_ADDRESS}" rel="noopener noreferrer">the project page</a>. It is public, so leave out
names, searches and anything else that is private.</p></section>""", person)


def problem(heading: str, message: str, person: Person | None = None) -> bytes:
    back = '<p><a href="/">Back to the search</a></p>' if person else (
        f'<p><a href="{SIGN_OUT}">Sign out and use another account</a></p>')
    return _page(heading, f'<div class="note bad" role="alert"><strong>{_text(heading)}</strong>'
                          f"<br>{_text(message)}</div>{back}", person)
