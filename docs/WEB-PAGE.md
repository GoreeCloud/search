# Web page

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.7 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-23T20:25:00Z |
| Format | UTF-8 Markdown |

`gc-search site` serves a page where people search the web and their own saved pages from any browser after signing in. It uses the design values of GoreeCloud UI, follows the light or dark setting of the device, and needs no script.

## How access works
1. A web server in front receives every request over HTTPS and asks the sign-in service about it. Without a valid sign-in the request ends there and never reaches Search.
2. The web server passes the request on through a private file socket, with the fixed identifier of the account in the header `X-Authentik-Uid`. Search has no network address of its own.
3. Search serves only accounts on its own list, and each sees only the collections named there. Removing a person works at the next request.

**The web server must remove `X-Authentik-*` headers that a visitor sends.** Otherwise anybody could claim to be somebody else.

## Set up
The folder of the socket must belong to you and be closed to everybody else.
```sh
install -d -m 700 ~/.local/share/goreecloud/search-site
gc-search site person add alex --account IDENTIFIER --read research --web
gc-search site on --socket ~/.local/share/goreecloud/search-site/search.sock \
    --address https://search.example.org/ --sign-in https://auth.example.org/
```
`gc-search site` shows whether the page is on and who may use it. `gc-search site off` stops it and keeps the list. The page can also run [in a container](CONTAINER.md).

An example for Caddy with Authentik, using a proxy provider in the mode "Forward auth (single application)":
```caddyfile
search.example.org {
    log_skip
    header Strict-Transport-Security "max-age=31536000"
    route {
        request_header -X-Authentik-*
        @signedout {
            method GET
            path /outpost.goauthentik.io/callback
            expression `{http.request.uri.query}.matches("(^|[?&])error=login_required(&|$)")`
        }
        handle @signedout {
            reverse_proxy unix//run/search/search.sock
        }
        @open {
            method GET
            path /icon.svg /favicon.ico /apple-touch-icon.png /icon-192.png /icon-512.png /icon-maskable.png /manifest.webmanifest /tokens.css /search.css /opensearch.xml
        }
        handle @open {
            reverse_proxy unix//run/search/search.sock
        }
        @signin {
            method GET
            path /outpost.goauthentik.io/start /outpost.goauthentik.io/callback /outpost.goauthentik.io/sign_out
        }
        handle @signin {
            reverse_proxy authentik:9000
        }
        respond /outpost.goauthentik.io/* 404
        forward_auth authentik:9000 {
            uri /outpost.goauthentik.io/auth/caddy
            copy_headers X-Authentik-Uid
            header_down Location "^(https://auth[.]example[.]org/application/o/authorize/[?].*)$" "$1&prompt=none"
        }
        reverse_proxy unix//run/search/search.sock
    }
}
```

With `prompt=none`, Authentik only looks whether somebody is signed in. If so, they go straight on, also when the four hours or so of this one application are over. If not, Authentik answers `login_required`, and Search shows its own page. Its button starts the ordinary sign-in and keeps what the person asked for. Without `@signedout`, `@open` and `header_down`, everything works as well, and people see Authentik's page first.

If the sign-in service itself is behind a gateway that lets only known requests through, allow two more for this application, both by GET: `/application/o/authorize/` with this application's own client and return address, and `/application/o/APPLICATION/end-session/`. Without the second one, signing out works but ends on a refusal.
`IDENTIFIER` is the value Authentik sends as `X-Authentik-Uid`. It never changes for an account, unlike a user name.

## On the home screen
A browser can add Search to the home screen of a phone or computer. The page names its icons in `/manifest.webmanifest`: one for Android, one that Android may cut into any shape, and `/apple-touch-icon.png` for iPhones. Devices fetch these files without signing in, so the gateway has to let the paths in `@open` through. With older rules everything else still works, and the device draws an icon of its own.

## Other apps and browsers
GoreeCloud Launcher, browsers and other apps can open a search by its address. **This address stays as it is:**
```
https://search.example.org/search?q=WORDS
```
It needs a signed-in browser, like every page. `/?q=WORDS` does the same. A search that arrives before signing in runs right afterwards.

Firefox, Zen and other browsers find `/opensearch.xml` on every page and can offer Search in their address bar. In Firefox for Android, enter `https://search.example.org/search?q=%s` as a custom search engine. Apps that show results themselves need the [API](API.md), which works on the same computer only.

## Websites that people choose
With `--websites`, a person gets the page "My websites". They enter an address, and Search keeps a copy of the text that they can search with "Only my pages", without a search engine and even when the website is offline.
```sh
gc-search site person add alex --account IDENTIFIER --read research --web --websites alex-websites
gc-search jobs on
```
- **The page never visits a website.** It only writes to the same private queue as the [API](API.md#crawls). `gc-search jobs` reads the website in a separate process, under every rule of the [crawl policy](CRAWL-POLICY.md): public addresses only, `robots.txt`, one request each second. Without `jobs on`, the page says that reading is turned off.
- **What is kept:** the page entered and the pages below its folder, 100 at most, three links deep, for 15 minutes at most. `example.org` and `www.example.org` count as one website.
- **Nothing that you add is updated by itself.** "Read again" asks for what has changed.
- **Removing** asks first, then deletes the pages, their words in the index and the record of the crawls. Pages that another chosen website also covers stay.
- The websites and their pages are in the named collection, which may be new. Everybody with the same collection shares its websites; `--read` with it lets somebody search them without changing them. Each collection can have 50 websites, and 10 may wait at a time.
- `gc-search jobs` shows these crawls as `websites:COLLECTION`. When nobody may choose websites for a collection any more, its crawls are cancelled and the pages stay.
- Only add websites that you may copy for yourself.

## Websites that people open often
A person with `--websites` can turn on "Websites you open often", linked from "My websites". Search then adds a website by itself when it was opened on three different days within 30 days: three a day and 30 in all at most, each like a website entered by hand.

- **Off by default.** Without it, links in results lead straight to their website and nothing is counted. With it, they lead through Search, which counts and passes on at once. These links work as long as the results are kept.
- **What is remembered** in `~/.local/state/goreecloud/search/habits.json`: names of websites and days. Never addresses of pages, times or words. Turning it off forgets the counts, and removing the person forgets everything.
- **What is left out:** `webapp/unsuitable.py` recognizes banks, health, mail, shopping, dating and adult websites, sign-in pages, very large platforms and the owner's other services by their names. It cannot know every such website.
- **Removing** a website while this is on also keeps it from coming back, even if the person added it. "Allow again" undoes that. A website that gives no page is taken away and not tried for 90 days.
- **Keeping up to date:** when such a website is opened again and its copy is older than a week, it is read again.

The add-on for Firefox in [GoreeCloud/firefox-add-ons](https://github.com/GoreeCloud/firefox-add-ons) counts on the device instead, also for websites opened without Search. It sends `POST /automatic/visited` with `names`, separated by spaces, 50 at most, and the header `X-GoreeCloud-Search: add-on`. Other websites cannot send this header, because Search allows no requests from other origins. The answer is 204, or 409 while the person has it turned off. For 14 days after a report, links in results are direct again.

## Introduction and tips
The first visit leads to an introduction of two or three steps. "Skip", "Close the introduction" and the first search all end it. Results and "My websites" each show one tip until "Got it" is pressed. "Show them again" under Help starts over.

A search opened with `?q=` comes first; the introduction then waits for the next visit without words. What an account has seen is in `~/.local/state/goreecloud/search/seen.json`: its identifier and up to three fixed names. If that file cannot be used, nothing is shown and searching goes on.

## Rules
- Text from websites is shown as text. The page allows no script, no frames and no content from elsewhere.
- Words travel in the body of a request. `https://search.example.org/?q=words` also works, so that another application can open a search. The page then moves on to an address without the words. If the sign-in has expired, the sign-in service sees that address too.
- A search or a change that another website sends is refused.
- "Only my pages" sends nothing to the web search service.
- Each person has 300 requests and 30 searches in a minute.
- Search keeps no history of searches, no log of requests and nothing in the browser. Names of opened websites are counted only for people who turned that on.
- Results have an address of their own that only this person can open, for an hour at most. Going back to them therefore works and does not search again. They are kept in memory only, 200 at most, and are gone when the page restarts, when the person gets other permissions, or when somebody changes the list of websites.
- The same search by the same person within ten minutes does not ask the web again, if every engine answered the first time.

## Known limits
- Other collections cannot be made or changed on the page. Use the commands.
- The list does not refresh by itself while a website is being read. Use "Check again".
- Websites that build their text with scripts give no text.
- When a sign-in expires, the next search leads to the sign-in and then to an empty search box.
- Screen readers have not been tested by people who use them.
