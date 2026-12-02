"""Only synthetic loopback browser fixture, never contacts real upstream."""
from unittest.mock import patch
from search import BoundedServer, Handler
class Fixture(Handler):
    pass
with patch("search.web",return_value=([{"url":"https://example.org/fixture","title":"Synthetic web result","content":"Public fixture"}],True)), patch("search.library",return_value=([{"url":"https://example.net/fixture","title":"Synthetic library result","description":"Public library fixture"}],False)):
    server=BoundedServer(("127.0.0.1",0),Fixture)
    import os
    os.environ["SEARCH_API_KEY"]="synthetic-browser-fixture-key-not-secret"
    os.environ["SEARCH_ORIGIN"]="http://127.0.0.1:"+str(server.server_port)
    print(server.server_port,flush=True)
    server.serve_forever()
