"""Sparing engines that refuse, with invented engines and an invented clock."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from federation.answer import ProviderError, WebAnswer, WebHit, read_answer
from federation.pauses import SCHEMA, Pauses, PatientWeb, _together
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


class Engines:
    """An invented service whose engines each do what a test wants."""
    service = "searxng.example.com"

    def __init__(self, **engines):
        self.engines = engines
        self.asked = []

    def ask(self, query, page=1, *, engines=None):
        self.asked.append(tuple(engines))
        hits, silent, reasons, unusable = [], [], [], []
        for name in engines:
            does = self.engines[name]
            if isinstance(does, Exception):
                raise does
            if type(does) is tuple:
                hits += [WebHit(f"https://{site}.example.com/", site, "", None, (name,)) for site in does]
            elif does == "unusable":
                unusable.append(name)
            else:
                silent.append(name)
                reasons.append(does)
        return WebAnswer(tuple(hits), tuple(silent), tuple(reasons), unusable=tuple(unusable))


class StandInTests(PauseCase):
    REFUSED = "asked too often"

    def search(self, engines, names=("alpha|beta", "gamma"), query="river", page=1):
        self.engines = engines
        engines.asked.clear()
        return PatientWeb(engines, names, self.pauses).ask(query, page)

    def test_they_take_turns_and_a_list_stays_with_one(self):
        engines, first = Engines(alpha=("a",), beta=("b",), gamma=("c",)), []
        for number in range(200):
            self.search(engines, query=f"river {number}")
            self.assertEqual(len(engines.asked), 1)
            self.assertEqual(engines.asked[0][1], "gamma")
            first.append(engines.asked[0][0])
            for page in (2, 3):
                self.search(engines, query=f"  RIVER   {number} ", page=page)
                self.assertEqual(engines.asked[0][0], first[-1])
        self.assertEqual(set(first), {"alpha", "beta"})
        self.assertTrue(70 < first.count("alpha") < 130, first.count("alpha"))

    def test_another_one_answers_in_the_same_search(self):
        for problem in (self.REFUSED, "wants proof of a person", "too slow", "", "a new error"):
            with self.subTest(problem=problem):
                self.path.unlink(missing_ok=True)
                engines = Engines(alpha=problem, beta=("b",), gamma=("c",))
                query = next(f"river {n}" for n in range(99)
                             if self.search(engines, query=f"river {n}") and len(engines.asked) == 2)
                self.assertEqual(engines.asked, [("alpha", "gamma"), ("beta",)])
                self.path.unlink(missing_ok=True)
                given = self.search(engines, query=query)
                self.assertEqual([hit.title for hit in given.hits], ["c", "b"])
                self.assertEqual((given.silent, given.left_out), ((), ()))
                self.search(engines, query=query)  # Only a slow one is asked again at once.
                self.assertEqual(engines.asked[0][0], "alpha" if problem == "too slow" else "beta")
                self.assertEqual(self.search(engines, query=query).left_out, ())

    def test_only_when_nobody_answers_it_is_said(self):
        engines = Engines(alpha=self.REFUSED, beta="wants proof of a person", gamma=("c",))
        given = self.search(engines)
        self.assertEqual(len(engines.asked), 2)
        self.assertEqual(sorted(engines.asked[0] + engines.asked[1]), ["alpha", "beta", "gamma"])
        self.assertEqual((len(given.silent), given.left_out), (1, ()))
        self.assertIn(given.reasons[0], (self.REFUSED, "wants proof of a person"))
        given = self.search(engines)
        self.assertEqual((engines.asked, given.silent, given.left_out),
                         ([("gamma",)], (), ("alpha",)))
        self.now += 2 * HOUR
        engines.engines["alpha"] = engines.engines["beta"] = ("a", "b")
        self.assertEqual(self.search(engines).left_out, ())

    def test_one_of_them_is_always_asked(self):
        engines = Engines(alpha=self.REFUSED, beta=self.REFUSED)
        self.search(engines, ("alpha|beta",))
        self.now += HOUR
        self.search(engines, ("alpha|beta",))
        self.assertEqual(len(engines.asked), 1)

    def test_nothing_found_is_no_failure(self):
        engines = Engines(alpha=(), beta=(), gamma=())
        given = self.search(engines)
        self.assertEqual((len(engines.asked), given), (2, WebAnswer()))
        self.assertFalse(self.path.exists())

    def test_useless_addresses_are_a_failure(self):
        engines = Engines(alpha="unusable", beta=("b",), gamma=("c",))
        for number in range(20):
            given = self.search(engines, query=f"river {number}")
            self.assertEqual(given.silent, ())
            self.assertEqual({hit.title for hit in given.hits}, {"b", "c"})
        self.assertEqual(self.pauses.choose(["alpha", "beta"]), (["beta"], ["alpha"]))
        given = self.search(Engines(alpha="unusable"), ("alpha",))
        self.assertEqual((given.silent, given.reasons), (("alpha",), ("its answer could not be used",)))

    def test_the_service_fails_in_the_second_round(self):
        engines = Engines(alpha=("a",), beta=ProviderError("timeout"), gamma=("c",))
        engines.engines["alpha"] = self.REFUSED
        kept = 0
        for number in range(12):
            self.path.unlink(missing_ok=True)
            try:
                given = self.search(engines, query=f"river {number}")
            except ProviderError:
                self.assertIn("beta", engines.asked[0])
                continue
            kept += 1
            self.assertEqual(([hit.title for hit in given.hits], given.silent), (["c"], ("alpha",)))
        self.assertGreater(kept, 0)

    def test_engines_that_the_service_adds_are_still_named(self):
        self.service.answer = WebAnswer(HITS, ("delta", "alpha"), ("too slow", ""))
        given = PatientWeb(self.service, ["alpha"], self.pauses).ask("river")
        self.assertEqual((given.silent, given.reasons), (("alpha", "delta"), ("", "too slow")))

    def test_the_last_resort(self):
        def ask(**engines):
            self.path.unlink(missing_ok=True)
            self.engines = Engines(**engines)
            web = PatientWeb(self.engines, ["alpha|beta", "gamma"], self.pauses, last_resort="omega")
            return web.ask("river", 2)
        given = ask(alpha=self.REFUSED, beta=(), gamma=("c",), omega=("o",))
        self.assertNotIn(("omega",), self.engines.asked)
        self.assertEqual([hit.title for hit in given.hits], ["c"])
        given = ask(alpha=self.REFUSED, beta=self.REFUSED, gamma="too slow", omega=("o", "p"))
        self.assertEqual(self.engines.asked[-1], ("omega",))
        self.assertEqual([hit.title for hit in given.hits], ["o", "p"])
        self.assertEqual((len(given.silent), given.silent[1], given.reasons[1]), (2, "gamma", "too slow"))
        for nothing in (self.REFUSED, (), ProviderError("timeout")):
            given = ask(alpha=self.REFUSED, beta=self.REFUSED, gamma=self.REFUSED, omega=nothing)
            self.assertEqual((self.engines.asked[-1], given.hits, len(given.silent)), (("omega",), (), 2))
            self.assertNotIn("omega", self.path.read_text())
        with self.assertRaises(ProviderError):  # The service itself is away.
            ask(alpha=ProviderError("x"), beta=ProviderError("x"), gamma=(), omega=("o",))
        self.assertNotIn(("omega",), self.engines.asked)

    def test_one_list_from_two_rounds(self):
        def hits(name, *sites):
            return [WebHit(f"https://{site}.example.com/", site, "", None, (name,)) for site in sites]
        both = _together([hits("alpha", "a", "b", "d"), hits("beta", "c", "b")])
        self.assertEqual([hit.title for hit in both], ["a", "c", "b", "d"])
        self.assertEqual([hit.engines for hit in both],
                         [("alpha",), ("beta",), ("alpha", "beta"), ("alpha",)])

    def test_the_first_reason_is_told(self):
        engines = Engines(alpha=self.REFUSED, beta="too slow", gamma=("c",))
        for number in range(8):
            self.path.unlink(missing_ok=True)
            given = self.search(engines, query=f"river {number}")
            self.assertEqual(given.silent, (engines.asked[0][0],))

    def test_what_counts_as_useless(self):
        def results(good, bad, engine="alpha"):
            return [*({"url": f"https://a{n}.example.com/", "engines": [engine]} for n in range(good)),
                    *({"url": f"http:///url?q={n}", "engines": [engine]} for n in range(bad))]
        for good, bad, useless in ((0, 3, True), (0, 2, False), (1, 9, False), (3, 0, False)):
            answer = read_answer(json.dumps({"results": results(good, bad)}).encode())
            self.assertEqual((len(answer.hits), answer.unusable), (good, ("alpha",) if useless else ()))
        answer = read_answer(json.dumps({"results": [*results(0, 5), *results(4, 0, "beta"), 7]}).encode())
        self.assertEqual((len(answer.hits), answer.unusable), (4, ("alpha",)))


class PageTests(PageCase):
    def test_a_left_out_engine_is_named_and_the_answer_is_still_remembered(self):
        self.service.answer = WebAnswer(HITS, left_out=("alpha",))
        for _ in range(2):
            self.search("river")
            self.assertIn("Did not answer: alpha (left out for now after a refusal).", self.text)
        self.assertEqual(len(self.service.asked), 1)


if __name__ == "__main__":
    unittest.main()
