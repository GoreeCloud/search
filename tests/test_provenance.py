import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from adapters.extraction import extract_html
from test_extraction import ARTICLE

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engines" / "trafilatura"

class IntegrityTests(unittest.TestCase):
    def test_manifest_exact(self):
        m = json.loads((ENGINE / "provenance.json").read_text())
        actual = {p.relative_to(ROOT).as_posix() for p in (ENGINE / "trafilatura").rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts}
        self.assertEqual(actual, {x["path"] for x in m["files"]})
        for item in m["files"]:
            p = ROOT / item["path"]
            self.assertFalse(p.is_symlink())
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), item["sha256"])
        self.assertEqual({x["path"].rsplit("/", 1)[-1] for x in m["files"] if x["modified"]},
                         {"__init__.py", "xml.py"})
    def test_no_network_module(self):
        import importlib.util
        self.assertIsNone(importlib.util.find_spec("trafilatura.downloads"))
        with patch("socket.socket", side_effect=AssertionError("network socket forbidden")):
            self.assertIsNotNone(extract_html(ARTICLE))
    def test_cli(self):
        p = subprocess.run([sys.executable, "-m", "cli.extract"], input=ARTICLE,
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("synthetic garden research", json.loads(p.stdout)["text"])
    def test_cli_rejects_invalid(self):
        p = subprocess.run([sys.executable, "-m", "cli.extract"], input=b"\xff",
                           capture_output=True, timeout=10)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(p.stdout, b"")
        self.assertNotIn(b"Traceback", p.stderr)
