"""Only synthetic loopback browser fixture, never contacts real upstream."""
from unittest.mock import patch
from search import BoundedServer, Handler, ROOT
class Fixture(Handler):
    def do_GET(self):
        # Label the test-only HTML without changing the actual Search runtime,
        # authentication, or external-consent behavior.
        if self.path == "/":
            html=(ROOT/"web"/"index.html").read_text(encoding="utf-8")
            marker='<form id="search">'
            assert html.count(marker)==1
            html=html.replace(marker, '<p class="hint" id="fixture-note">Offline test preview · Sample results only. Try synthetic-density.</p>'+marker,1)
            html=html.replace('aria-describedby="privacy"','aria-describedby="fixture-note privacy"',1)
            html=html.replace('<span>Developer preview</span>','<span>Offline test preview</span>',1)
            return self.send(200,html.encode("utf-8"),"text/html; charset=utf-8")
        return super().do_GET()
def fixture_source(url, title, partial):
    def find(q, *_args, **_kwargs):
        if q == "synthetic-outage":
            raise ValueError("synthetic source outage")
        if q=="synthetic-locale" and url.startswith("https://example.org/") and _kwargs.get("language")!="fr-CA":
            raise ValueError("locale missing")
        if q=="synthetic-density":
            titles=["Documentation and getting started","Configuration reference","Troubleshooting and recovery","Accessibility guidelines","API reference and integration examples","Release notes and compatibility","Community resources and tutorials","Frequently asked questions","Performance and deployment notes","Security and privacy overview"]
            return [{"url":url.rstrip("/")+"/"+str(i),"title":title+" — "+("Public library" if "example.net" in url else "Web documentation"),"description":"Synthetic documentation excerpt for layout qualification. Learn about configuration, supported workflows, and practical guidance. No external resource is requested or loaded."} for i,title in enumerate(titles)],False
        if q=="synthetic-news":
            return [{"url":"https://example.org/old","title":"Older news","pubdate":"2024-02-29"},{"url":"https://example.org/unknown","title":"Undated news","pubdate":"yesterday"},{"url":"https://example.org/new","title":"Newer news","pubdate":"2026-12-02T00:30:00+00:00"}],False
        return [{"url":url,"title":title,"description":"Public fixture","resolution":"1200x800","duration":3661,"img_format":"png","author":"Synthetic author","img_src":"https://example.invalid/no-fetch.png","iframe_src":"https://example.invalid/no-fetch"}], partial
    return find

with patch("search.web",side_effect=fixture_source("https://example.org/fixture","Synthetic web result",True)), patch("search.library",side_effect=fixture_source("https://example.net/fixture","Synthetic library result",False)):
    server=BoundedServer(("127.0.0.1",0),Fixture)
    import os
    os.environ["SEARCH_API_KEY"]="synthetic-browser-fixture-key-not-secret"
    os.environ["SEARCH_ORIGIN"]="http://127.0.0.1:"+str(server.server_port)
    print(server.server_port,flush=True)
    server.serve_forever()
