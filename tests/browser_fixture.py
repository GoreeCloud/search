"""Only synthetic loopback browser fixture, never contacts real upstream."""
from unittest.mock import patch
from search import BoundedServer, Handler
class Fixture(Handler):
    pass
def fixture_source(url, title, partial):
    def find(q, *_args, **_kwargs):
        if q == "synthetic-outage":
            raise ValueError("synthetic source outage")
        return [{"url":url,"title":title,"description":"Public fixture"}], partial
    return find

with patch("search.web",side_effect=fixture_source("https://example.org/fixture","Synthetic web result",True)), patch("search.library",side_effect=fixture_source("https://example.net/fixture","Synthetic library result",False)):
    server=BoundedServer(("127.0.0.1",0),Fixture)
    import os
    os.environ["SEARCH_API_KEY"]="synthetic-browser-fixture-key-not-secret"
    os.environ["SEARCH_ORIGIN"]="http://127.0.0.1:"+str(server.server_port)
    print(server.server_port,flush=True)
    server.serve_forever()
