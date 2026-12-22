"""The sandboxed document reader, with honest, hostile and lying documents."""
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from crawling.content import ContentRejected
from crawling.job import Crawler, CrawlScope
from crawling.reading import read_document
from crawling.urls import parse_url
from test_crawl_job import SITE, World, article, reasons
from workers.client import IsolatedReader
from workers.sandbox import lock_down

BASE = parse_url("https://example.com/dir/page")
MIB = 1024 * 1024
HONEST = {"index": True, "links": [], "rejected": [], "failure": "", "text": "text",
          "title": ""}


def hostile(**options):
    return IsolatedReader(module="hostile_worker", **options)


class HonestDocumentTests(unittest.TestCase):
    def test_same_answer_as_reading_in_process(self):
        reader = IsolatedReader()
        for name, html, header in (
            ("no title", b"<p>word", ""), ("odd title", b"<title> a\n\x1b b </title><p>x", ""),
            ("article", article("garden", "/a", "b?q=\u00e9", "javascript:x", "//\u00e9.com/",
                                "https://[::1/", "https://10.0.0.1/"), ""),
            ("noindex", article("river", "/a"), "noindex"),
            ("nofollow", article("river", "/a"), "nofollow"),
            ("meta", article("river", head="<meta name=robots content=none>"), ""),
            ("no text", b"<p>x", ""), ("tables", b"<table><tr><td>a" * 200, ""),
            ("unicode", article("caf\u00e9 \U0001f33f \u0627\u0644"), ""),
            ("unclosed", b"<div>" * 20_000, ""), ("controls", b"<p>a\x01\x0b\x7f" * 90, ""),
        ):
            with self.subTest(name=name):
                self.assertEqual(reader(html, BASE, header, 20),
                                 read_document(html, BASE, header, 20))

    def test_rejections_cross_the_boundary(self):
        with self.assertRaises(ContentRejected) as caught:
            IsolatedReader()(b"<!-- nothing -->", BASE, "", 5)
        self.assertEqual(caught.exception.reason, "unparseable_html")

    def test_link_limit(self):
        document = IsolatedReader()(article("a", *(f"/{i}" for i in range(9))), BASE, "", 3)
        self.assertEqual((len(document.links), document.rejected), (3, ("link_limit",)))

    def test_no_private_environment_is_passed(self):
        with (patch.dict(os.environ, {"SYNTHETIC_SECRET": "x"}),
              patch("workers.client.subprocess.Popen", side_effect=InterruptedError) as popen,
              self.assertRaises(InterruptedError)):
            IsolatedReader()(b"x", BASE, "", 1)
        self.assertEqual(set(popen.call_args.kwargs["env"]), {"LC_ALL", "PYTHONPATH"})


class HostileDocumentTests(unittest.TestCase):
    def assert_rejected(self, reason, reader, html, limit=5):
        started = time.monotonic()
        with self.assertRaises(ContentRejected) as caught:
            reader(html, BASE, "", limit)
        self.assertEqual(caught.exception.reason, reason)
        return time.monotonic() - started

    def test_a_taken_over_worker_is_contained(self):
        document = hostile()(b"attempts", BASE, "", 5)
        self.assertEqual(document.extraction.text, "contained")
        self.assertFalse(Path("/tmp/escaped").exists())

    def test_cpu_limit(self):
        elapsed = self.assert_rejected(
            "reader_timeout", hostile(cpu_seconds=1, wall_seconds=30), b"spin")
        self.assertLess(elapsed, 10)

    def test_wall_limit(self):
        elapsed = self.assert_rejected("reader_timeout", hostile(wall_seconds=1.5), b"hang")
        self.assertGreater(elapsed, 1.4)
        self.assertLess(elapsed, 5)

    def test_memory_limit(self):
        self.assert_rejected("reader_crashed", hostile(memory_bytes=256 * MIB), b"allocate")

    def test_output_limit(self):
        elapsed = self.assert_rejected("reader_crashed", hostile(wall_seconds=30), b"flood")
        self.assertLess(elapsed, 10)

    def test_crashes(self):
        for order in (b"quit", b"fault", b"x32"):
            with self.subTest(order=order):
                self.assert_rejected("reader_crashed", hostile(), order)

    def test_expensive_synthetic_page_is_stopped(self):
        page = b"<p>a" * 100_000
        self.assert_rejected("reader_timeout", IsolatedReader(cpu_seconds=2), page)

    def test_lying_answers_are_refused(self):
        def changed(**changes):
            return json.dumps({**HONEST, **changes}).encode()
        for name, answer in {
            "silent": b"silent", "not json": b"{", "number": b"1", "list": b"[]",
            "string": b'"reason"', "deep": b"[" * 100_000, "missing": b"{}",
            "invalid utf-8": b"\xff",
            "bad reason": b'{"reason": "<script>"}', "reason type": b'{"reason": 1}',
            "private link": changed(links=["https://10.0.0.1/"]),
            "file link": changed(links=["file:///etc/passwd"]),
            "uncanonical link": changed(links=["https://EXAMPLE.com/a/../b"]),
            "too many links": changed(links=["https://example.com/"] * 6),
            "links type": changed(links="https://example.com/"),
            "link type": changed(links=[1]), "index type": changed(index=1),
            "rejected type": changed(rejected=[None]),
            "too many rejected": changed(rejected=["a"] * 7),
            "long text": changed(text="x" * (128 * 1024 + 1)),
            "empty text": changed(text=""), "text type": changed(text=["x"]),
            "surrogate": changed(text="\ud800"), "title type": changed(title=None),
            "long title": changed(title="x" * 301),
            "title control": changed(title="a\x1b[31m"),
            "text without permission": changed(index=False),
            "text with failure": changed(failure="no_text"),
            "no text or failure": changed(text=None),
        }.items():
            with self.subTest(name=name):
                self.assert_rejected("reader_invalid", RawReader(answer), b"x")
        self.assertEqual(RawReader(changed())(b"x", BASE, "", 5).extraction.text, "text")

    def test_answers_travel_through_the_real_pipe(self):
        self.assert_rejected("reader_invalid", hostile(), b"silent")
        self.assert_rejected("reader_invalid", hostile(), b"{}")


class RawReader(IsolatedReader):
    """Skip the process and return a prepared answer."""

    def __init__(self, output):
        super().__init__()
        self.output = b"" if output == b"silent" else output

    def _run(self, request):
        return self.output


class CrawlTests(unittest.TestCase):
    def test_a_job_continues_after_a_page_kills_its_worker(self):
        world = World({f"{SITE}/": article("home", "/bad", "/good"),
                       f"{SITE}/bad": b"<p>a" * 100_000,
                       f"{SITE}/good": article("good")})
        report = Crawler(CrawlScope(frozenset({"example.com"})), world, world.resolve,
                         IsolatedReader(cpu_seconds=2), clock=lambda: world.time,
                         sleep=world.sleep).run([f"{SITE}/"])
        self.assertEqual(report.stopped, "complete")
        self.assertEqual(reasons(report), {"/": "extracted", "/bad": "reader_timeout",
                                           "/good": "extracted"})


class RealWorkerTests(unittest.TestCase):
    def test_privileges_are_gone_before_any_input_arrives(self):
        reader = IsolatedReader(cpu_seconds=7, memory_bytes=700 * MIB)
        with subprocess.Popen(reader._command, stdin=subprocess.PIPE, cwd="/",
                              stdout=subprocess.PIPE, env=reader._environment) as process:
            self.addCleanup(process.kill)
            state = {}
            deadline = time.monotonic() + 20
            while state.get("Seccomp") != "2" and time.monotonic() < deadline:
                self.assertIsNone(process.poll())
                time.sleep(0.05)
                lines = Path(f"/proc/{process.pid}/status").read_text().splitlines()
                state = dict(line.split(":\t", 1) for line in lines if ":\t" in line)
            limits = Path(f"/proc/{process.pid}/limits").read_text()
            process.kill()
        self.assertEqual((state["Seccomp"], state["NoNewPrivs"], state["Threads"]),
                         ("2", "1", "1"))
        self.assertRegex(limits, r"Max cpu time +7 +8 ")
        self.assertRegex(limits, rf"Max address space +{700 * MIB} +{700 * MIB} ")
        self.assertRegex(limits, r"Max file size +0 +0 ")
        self.assertRegex(limits, r"Max core file size +0 +0 ")


class AvailabilityTests(unittest.TestCase):
    def test_verify(self):
        IsolatedReader().verify()
        no_text = json.dumps({**HONEST, "text": None, "failure": "no_text"}).encode()
        for reader in (IsolatedReader(module="no_such_module"), hostile(),
                       IsolatedReader(memory_bytes=8 * MIB), RawReader(no_text)):
            with self.assertRaises(RuntimeError):
                reader.verify()

    def test_lock_down_refuses_unsupported_conditions(self):
        with (patch("workers.sandbox.platform.machine", return_value="aarch64"),
              self.assertRaises(RuntimeError)):
            lock_down()
        release = threading.Event()
        self.addCleanup(release.set)
        threading.Thread(target=release.wait, daemon=True).start()
        with self.assertRaises(RuntimeError):
            lock_down()
        self.assertTrue(Path(sys.executable).exists())


if __name__ == "__main__":
    unittest.main()
