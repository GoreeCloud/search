"""Run only in the qualified read-only, nonroot Search image (stdin Python script)."""
import os
from pathlib import Path
import threading
import urllib.request
from search import ROOT, STATIC, BoundedServer, Handler

assert os.getuid() == 65532
assert os.getgid() == 65532
server = BoundedServer(("127.0.0.1", 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    for path, (relative, mime) in STATIC.items():
        expected = (ROOT / "web" / relative).read_bytes()
        assert expected
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path)
        with urllib.request.urlopen(request, timeout=3) as response:
            assert response.status == 200, path
            assert response.headers["Content-Type"] == mime, path
            assert response.headers["Cache-Control"] == "no-store", path
            assert response.read() == expected, path
    print(f"PACKAGED_ASSETS_PASS: {len(STATIC)} routes, exact bytes, UID 65532")
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)
