"""Process lifecycle tests; loopback only, no live backends."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import unittest
import urllib.request

ROOT=Path(__file__).resolve().parent.parent

class Shutdown(unittest.TestCase):
    def test_idle_sigterm_and_sigint_exit_cleanly(self):
        for sig in (signal.SIGTERM,signal.SIGINT):
            with self.subTest(signal=sig):
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1",0))
                    port=sock.getsockname()[1]
                env=os.environ.copy()
                for name in list(env):
                    if name.startswith(("SEARCH_","SEARXNG_","MEILI_","IDENTITY_")):
                        env.pop(name)
                env["SEARXNG_URL"]="http://127.0.0.1:9"
                process=subprocess.Popen([sys.executable,"-B",str(ROOT/"search.py"),"--port",str(port)],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                try:
                    for _ in range(60):
                        if process.poll() is not None:self.fail("server exited before health")
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz",timeout=.5) as r:
                                if r.status==200:break
                        except OSError:pass
                        time.sleep(.05)
                    else:self.fail("server not ready")
                    process.send_signal(sig)
                    self.assertEqual(process.wait(timeout=5),0)
                finally:
                    if process.poll() is None:
                        process.kill();process.wait(timeout=5)

if __name__=="__main__":unittest.main()
