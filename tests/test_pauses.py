"""Sparing engines that refuse, with invented engines and an invented clock."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from federation.answer import ProviderError, WebAnswer, read_answer
from federation.pauses import SCHEMA, Pauses, PatientWeb
from federation.search import find
from library.store import Library
from test_web_page import PageCase
from test_web_search import FakeService, body, entry, web

HOUR = 3600
HITS = tuple(web("https://example.com/web"))


def refused(*names, reason="asked too often"):
    return WebAnswer(HITS, names, (reason,) * len(names))


class PauseCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "state/engine-pauses.json"
        self.now = 1_000_000.0
        self.pauses = Pauses(self.path, lambda: self.now)
        self.service = FakeService(WebAnswer(HITS))
        self.web = PatientWeb(self.service, ["alpha", "beta"], self.pauses)

    def ask(self, answer=None):
        """Search once. Return which engines were asked and which were left out."""
        self.service.answer = answer or WebAnswer(HITS)
        given = self.web.ask("river")
        return self.service.engines, given.left_out


class PauseTests(PauseCase):
    def test_each_refusal_doubles_the_pause_and_an_answer_ends_it(self):
        for hours in (2, 4, 8, 16, 24, 24):
            self.assertEqual(self.ask(refused("alpha")), (["alpha", "beta"], ()))
            self.now += hours * HOUR - 1
            self.assertEqual(self.ask(), (["beta"], ("alpha",)))
            self.now += 1
        self.assertEqual(self.ask(), (["alpha", "beta"], ()))
        self.assertEqual(self.ask(refused("alpha")), (["alpha", "beta"], ()))
        self.now += 2 * HOUR
        self.assertEqual(self.ask(), (["alpha", "beta"], ()))

    def test_an_engine_that_was_not_asked_keeps_its_pause(self):
        self.ask(refused("alpha"))
        for _ in range(3):
            self.assertEqual(self.ask(), (["beta"], ("alpha",)))
        self.now += 2 * HOUR
        self.assertEqual(self.ask(), (["alpha", "beta"], ()))

    def test_somebody_is_always_asked(self):
        self.ask(refused("alpha"))
        self.now += HOUR
        self.assertEqual(self.ask(refused("beta")), (["beta"], ("alpha",)))
        self.assertEqual(self.ask(refused("alpha")), (["alpha"], ("beta",)))
        self.assertEqual(self.ask(refused("beta")), (["beta"], ("alpha",)))
        only = PatientWeb(self.service, ["alpha"], self.pauses)
        self.assertEqual(only.ask("river").left_out, ())
        self.assertEqual(self.service.engines, ["alpha"])

    def test_only_refusals_count(self):
        for reason in ("too slow", "", "something else"):
            self.ask(refused("alpha", reason=reason))
            self.assertEqual(self.ask(), (["alpha", "beta"], ()), reason)
        self.assertFalse(self.path.exists())
        for reason in ("wants proof of a person", "refuses this server"):
            self.ask(refused("alpha", reason=reason))
            self.assertEqual(self.ask(), (["beta"], ("alpha",)), reason)
            self.path.unlink()

    def test_a_slow_engine_does_not_end_or_prolong_its_history(self):
        self.ask(refused("alpha"))
        self.now += 2 * HOUR
        self.ask(refused("alpha", reason="too slow"))
        self.ask(refused("alpha"))
        self.now += 3 * HOUR
        self.assertEqual(self.ask(), (["beta"], ("alpha",)))

    def test_a_pause_of_the_service_is_no_new_refusal(self):
        for _ in range(3):
            answer = refused("alpha", reason="asked too often, paused for now")
            self.assertEqual(self.ask(answer), (["alpha", "beta"], ()))
            self.now += 2 * HOUR - 1
            self.assertEqual(self.ask(), (["beta"], ("alpha",)))
            self.now += 1

    def test_the_words_of_the_service_lead_to_a_pause(self):
        self.ask(read_answer(body(entry(), silent=[["alpha", "too many requests"]])))
        self.assertEqual(self.ask(), (["beta"], ("alpha",)))

    def test_a_service_that_fails_changes_nothing(self):
        self.service.answer = ProviderError("timeout")
        with self.assertRaises(ProviderError):
            self.web.ask("river")
        self.assertFalse(self.path.exists())

    def test_the_list_names_who_was_left_out(self):
        self.ask(refused("alpha"))
        self.service.answer = WebAnswer(HITS, ("beta",))
        found = find(Library(self.folder / "none"), [], "river", web=self.web)
        self.assertEqual(found.silent, ("beta", "alpha"))
        self.assertEqual(found.reasons, ("", "left out for now after a refusal"))


class FileTests(PauseCase):
    def test_everybody_shares_it_privately(self):
        self.addCleanup(os.umask, os.umask(0))
        self.ask(refused("alpha"))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual([path.name for path in self.path.parent.iterdir()], [self.path.name])
        self.assertNotIn("river", self.path.read_text())
        other = Pauses(self.path, lambda: self.now)
        self.assertEqual(other.choose(["alpha", "beta"]), (["beta"], ["alpha"]))
        other.note(["alpha"], WebAnswer(HITS))
        self.assertEqual(self.pauses.choose(["alpha", "beta"]), (["alpha", "beta"], []))

    def test_a_damaged_file_is_the_same_as_none(self):
        self.path.parent.mkdir()
        good = {"until": self.now + HOUR, "refusals": 1}
        for text in ("", "[]", "null", json.dumps({"schema": "x", "engines": {"alpha": good}}),
                     *(json.dumps({"schema": SCHEMA, "engines": engines}) for engines in (
                         [], {"alpha": 1}, {"alpha": {}}, {"alpha": {**good, "until": "x"}},
                         {"alpha": {**good, "refusals": None}}))):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertEqual(self.ask(), (["alpha", "beta"], ()))
        self.ask(refused("alpha"))
        self.assertEqual(self.ask(), (["beta"], ("alpha",)))

    def test_a_wrong_clock_cannot_pause_for_long(self):
        self.now += 365 * 24 * HOUR
        self.ask(refused("alpha"))
        self.now -= 365 * 24 * HOUR
        self.assertEqual(self.ask(), (["alpha", "beta"], ()))

    def test_a_full_disk_still_spares_the_engine(self):
        with patch("federation.pauses.os.replace", side_effect=OSError(28, "full")):
            self.ask(refused("alpha"))
        self.assertEqual(self.ask(), (["beta"], ("alpha",)))
        self.now += 2 * HOUR
        self.ask(refused("alpha"))
        self.assertEqual(json.loads(self.path.read_text())["engines"]["alpha"]["refusals"], 2)
        self.assertEqual(self.ask(), (["beta"], ("alpha",)))
        Pauses(self.path, lambda: self.now).note(["alpha"], WebAnswer(HITS))
        self.assertEqual(self.ask(), (["alpha", "beta"], ()))


class PageTests(PageCase):
    def test_a_left_out_engine_is_named_and_the_answer_is_still_remembered(self):
        self.service.answer = WebAnswer(HITS, left_out=("alpha",))
        for _ in range(2):
            self.search("river")
            self.assertIn("Did not answer: alpha (left out for now after a refusal).", self.text)
        self.assertEqual(len(self.service.asked), 1)


if __name__ == "__main__":
    unittest.main()
