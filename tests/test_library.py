"""Collections, their index and the library command. Synthetic data only."""
import contextlib
import io
import json
import os
import random
import sqlite3
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from cli.crawl import main as crawl_main
from cli.library import main
from library.query import InvalidQuery, to_expression
from library.records import Harvest, Record, read_report
from library.store import Library, LibraryError
from test_crawl_job import SITE, World, article

EARLY, LATE = "2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00"


def record(number, text, title="", at=EARLY):
    return Record(f"https://example.com/{number}", title, text,
                  sha256(text.encode()).hexdigest(), "synthetic", at)


class LibraryCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.library = Library(self.folder / "library")

    def open(self, name="research", *records, create=True):
        collection = self.library.open(name, create=create)
        self.addCleanup(collection.close)
        if records:
            collection.add(Harvest(records, (), LATE))
        return collection

    @staticmethod
    def urls(collection, query, **options):
        return [hit.url.rpartition("/")[2] for hit in collection.search(query, **options).hits]


class SearchTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.collection = self.open("research",
            record(1, "The garden has a caf\u00e9 beside the river.", "Garden notes"),
            record(2, "Gardens and rivers. The river bank is quiet.", "Rivers"),
            record(3, "A quiet bank for savings accounts.", "Money"),
            record(4, "Covid-19 rules, C++ and state-of-the-art AND OR NOT.", "Odd words"))

    def test_matching(self):
        for query, expected in {
            "garden": {"1", "2"}, "GARDENS": {"1", "2"}, "cafe": {"1"}, "caf\u00e9": {"1"},
            "river bank": {"2"}, "bank": {"2", "3"}, '"river bank"': {"2"},
            '"bank river"': set(), "bank -river": {"3"}, 'bank -"river bank"': {"3"},
            "sav*": {"3"}, "covid-19": {"4"}, "state-of-the-art": {"4"}, "money": {"3"},
            "absent": set(), "garden absent": set(), '"river bank': {"2"},
            "river ! ?": {"1", "2"}, "AND river": {"2"}, "NOT": {"4"}, "OR": {"4"},
        }.items():
            with self.subTest(query=query):
                self.assertEqual(set(self.urls(self.collection, query)), expected)

    def test_small_words_do_not_have_to_appear(self):
        collection = self.open("drains", record(1, "Unclog a drain with hot water.", "Drains"),
                               record(2, "How the river came to be. The WHO reports."),
                               record(3, "Our IT department."))
        for query, expected in {
            "how to unclog a drain": {"1"}, "How do I unclog my drain?": {"1"},
            "What\u2019s a drain": {"1"}, "what's a drain": {"1"},
            '"how to" drain': set(), '"how" drain': set(), "HOW drain": set(),
            "drain -a": set(), "how": {"2"}, "to be": {"2"}, "the who": {"2"},
            "WHO water": set(), "who water": {"1"}, "WHO river": {"2"}, "drain it": set(),
            "how river*": {"2"}, "how* drain": set(),
        }.items():
            with self.subTest(query=query):
                self.assertEqual(set(self.urls(collection, query)), expected)

    def test_order_total_and_pages(self):
        self.assertEqual(self.urls(self.collection, "river"), ["2", "1"])
        found = self.collection.search("the", limit=1)
        self.assertEqual((found.total, len(found.hits)), (3, 1))
        pages = [self.urls(self.collection, "the", limit=1, offset=i) for i in range(4)]
        self.assertEqual(sum(pages, []), self.urls(self.collection, "the"))
        for options in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
            with self.assertRaises(ValueError):
                self.collection.search("the", **options)

    def test_a_title_match_counts_for_more(self):
        collection = self.open("titles", record(1, "forest " * 3 + "tree " * 9, "Notes"),
                               record(2, "tree " * 12, "Forest"), record(3, "tree " * 12, "x"))
        self.assertEqual(self.urls(collection, "forest"), ["2", "1"])

    def test_hit_carries_its_evidence(self):
        hit = self.collection.search("savings").hits[0]
        self.assertEqual((hit.title, hit.url, hit.fetched_at),
                         ("Money", "https://example.com/3", EARLY))
        self.assertIn("savings accounts", hit.excerpt)

    def test_nothing_typed_reaches_the_expression_language(self):
        for query in ('title:money', '{title}: money', 'money) OR (garden', '"" OR garden"',
                      "NEAR(garden river)", "garden^2", "^garden", "garden + river", "a" * 512,
                      "'; DROP TABLE documents; --", "((((" * 100 + "a", '"' * 99 + "a",
                      "\x00garden", "\u202egarden", "-a b", "*a*", "a**"):
            with self.subTest(query=query[:30]):
                self.collection.search(query)
        self.assertEqual(self.urls(self.collection, "title:money"), [])
        rng = random.Random(20261222)
        for _ in range(3_000):
            query = "".join(rng.choices('ab "-*()^:+{},\\\'\n\x00\u00e9ANDORT;', k=rng.randint(1, 40)))
            with contextlib.suppress(InvalidQuery):
                self.collection.search(query)
        self.assertEqual(len(self.collection), 4)

    def test_unusable_queries(self):
        for query in ("", "   ", "!?", "-garden", '""', "*", "a" * 513, "a " * 33):
            with self.subTest(query=query[:10]), self.assertRaises(InvalidQuery):
                to_expression(query)


class StoreTests(LibraryCase):
    def test_changes(self):
        collection = self.open()
        first = Harvest((record(1, "old garden"), record(2, "river")), (), EARLY)
        self.assertEqual(collection.add(first).added, 2)
        self.assertEqual(collection.add(first).unchanged, 2)
        changes = collection.add(Harvest((record(1, "new forest", at=LATE),), (), LATE))
        self.assertEqual((changes.updated, len(collection)), (1, 2))
        self.assertEqual((self.urls(collection, "garden"), self.urls(collection, "forest")),
                         ([], ["1"]))
        self.assertEqual(collection.add(first).outdated, 1)
        self.assertEqual(self.urls(collection, "forest"), ["1"])
        collection.add(Harvest((record(2, "river", at=LATE),), (), LATE))
        self.assertEqual(collection.get(2).fetched_at, LATE)
        collection.add(Harvest((record(2, "river", "Title", at=LATE),), (), LATE))
        self.assertEqual(self.urls(collection, "title"), ["2"])
        collection.verify()

    def test_a_failed_harvest_changes_nothing(self):
        collection = self.open("research", record(1, "garden"))
        with patch.object(type(collection), "_add", side_effect=["added", RuntimeError]):
            with self.assertRaises(RuntimeError):
                collection.add(Harvest((record(2, "b"), record(3, "c")),
                                       ("https://example.com/1",), LATE))
        self.assertEqual((len(collection), self.urls(collection, "garden")), (1, ["1"]))

    def test_withdrawn_pages_are_deleted_unless_newer(self):
        collection = self.open("research", record(1, "garden"), record(2, "garden", at=LATE))
        gone = ("https://example.com/1", "https://example.com/2", "https://example.com/9")
        self.assertEqual(collection.add(Harvest((), gone, EARLY)).withdrawn, 1)
        self.assertEqual(self.urls(collection, "garden"), ["2"])

    def test_deleted_content_is_gone_from_the_file(self):
        secret = "zyxwvutsrq"
        collection = self.open("research", record(1, f"garden {secret} " * 50, secret),
                               *(record(i, f"garden number {i}") for i in range(2, 300)))
        path = self.folder / "library/research.sqlite3"
        self.assertIn(secret.encode(), path.read_bytes())
        self.assertTrue(collection.delete(1))
        self.assertFalse(collection.delete(1))
        self.assertEqual(self.urls(collection, secret), [])
        self.assertIsNone(collection.get(1))
        collection.verify()
        for file in path.parent.iterdir():
            self.assertNotIn(secret[:6].encode(), file.read_bytes())

    def test_replaced_content_is_gone_from_the_file(self):
        collection = self.open("research", record(1, "zyxwvutsrq " * 50),
                               *(record(i, f"garden number {i}") for i in range(2, 300)))
        collection.add(Harvest((record(1, "forest", at=LATE),), (), LATE))
        self.assertNotIn(b"zyxwvu", (self.folder / "library/research.sqlite3").read_bytes())

    def test_index_agrees_with_a_simple_model_after_random_changes(self):
        rng = random.Random(20261222)
        words = [f"w{letter}x" for letter in "abcdefghijkl"]
        collection, model, clock = self.open(), {}, 0
        for _ in range(400):
            clock += 1
            at = f"2026-01-01T{clock // 60:02}:{clock % 60:02}:00+00:00"
            number = rng.randrange(8)
            if rng.random() < 0.3:
                known = collection._db.execute(
                    "SELECT id FROM documents WHERE url = ?",
                    (f"https://example.com/{number}",)).fetchone()
                self.assertEqual(known is not None, str(number) in model)
                if known:
                    collection.delete(known[0])
                    del model[str(number)]
            elif rng.random() < 0.2:
                collection.add(Harvest((), (f"https://example.com/{number}",), at))
                model.pop(str(number), None)
            else:
                chosen = rng.choices(words, k=rng.randint(1, 6))
                collection.add(Harvest((record(number, " ".join(chosen), at=at),), (), at))
                model[str(number)] = set(chosen)
            collection.verify()
            word = rng.choice(words)
            self.assertEqual(set(self.urls(collection, word)),
                             {name for name, text in model.items() if word in text})

    def test_numbers_are_never_reused(self):
        collection = self.open("research", record(1, "a"), record(2, "b"))
        collection.delete(2)
        collection.add(Harvest((record(3, "c"),), (), LATE))
        self.assertIsNone(collection.get(2))
        self.assertEqual(collection.get(3).text, "c")

    def test_rebuilt_index_gives_identical_results(self):
        rng = random.Random(7)
        words = [f"w{i}" for i in range(60)]
        collection = self.open("research", *(record(
            i, " ".join(rng.choices(words, k=40)), " ".join(rng.choices(words, k=3)))
            for i in range(300)))
        for number in range(1, 300, 7):
            collection.delete(number)
        queries = [*words, *(" ".join(rng.sample(words, 2)) for _ in range(60))]
        before = [collection.search(query, limit=100) for query in queries]
        collection._db.execute("INSERT INTO terms(terms) VALUES('delete-all')")
        self.assertEqual(collection.search("w1").total, 0)
        with self.assertRaises(LibraryError):
            collection.verify()
        collection.rebuild()
        collection.verify()
        self.assertEqual([collection.search(query, limit=100) for query in queries], before)

    def test_backup_restores_an_equal_collection(self):
        collection = self.open("research", record(1, "garden"), record(2, "river"))
        target = self.folder / "library/restored.sqlite3"
        collection.backup(target)
        with self.assertRaises(FileExistsError):
            collection.backup(target)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        collection.delete(1)
        restored = self.open("restored", create=False)
        restored.verify()
        self.assertEqual((self.urls(restored, "garden"), len(collection)), (["1"], 1))


class IsolationTests(LibraryCase):
    def test_one_collection_cannot_reach_another(self):
        family = self.open("family", record(1, "private garden"), record(2, "private river"))
        research = self.open("research", record(3, "public garden"))
        self.assertEqual(self.urls(research, "private"), [])
        self.assertEqual(research.search("garden").total, 1)
        self.assertIsNone(research.get(2))
        self.assertFalse(research.delete(2))
        research.add(Harvest((), ("https://example.com/1", "https://example.com/2"), LATE))
        research.rebuild()
        self.assertEqual((len(family), self.urls(family, "private garden")), (2, ["1"]))
        self.library.remove("research")
        self.assertEqual((list(self.library.names()), len(family)), (["family"], 2))

    def test_names_cannot_leave_the_folder(self):
        for name in ("", "..", "../x", "a/b", "/etc/x", "A", "a b", "-a", "a-", ".a", "a.b",
                     "a\x00", "a\n", "\u00e9", "a" * 64):
            with self.subTest(name=name):
                with self.assertRaisesRegex(LibraryError, "A collection name uses"):
                    self.library.open(name, create=True)
                with self.assertRaisesRegex(LibraryError, "A collection name uses"):
                    self.library.remove(name)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_links_and_missing_collections(self):
        self.open("family")
        folder = self.folder / "library"
        (folder / "link.sqlite3").symlink_to(folder / "family.sqlite3")
        for name in ("link", "absent"):
            for action in (self.library.open, self.library.remove):
                with self.assertRaises(LibraryError):
                    action(name)
        self.assertEqual(list(self.library.names()), ["family"])

    def test_files_are_private(self):
        self.addCleanup(os.umask, os.umask(0))
        self.open("family", record(1, "a"))
        folder = self.folder / "library"
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        for file in folder.iterdir():
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)

    def test_other_files_are_refused(self):
        folder = self.folder / "library"
        folder.mkdir()
        (folder / "text.sqlite3").write_text("not a database, but long enough to be read" * 50)
        with contextlib.closing(sqlite3.connect(folder / "other.sqlite3")) as other:
            other.executescript("CREATE TABLE t(a); PRAGMA user_version = 1;")
        self.open("newer").close()
        with contextlib.closing(sqlite3.connect(folder / "newer.sqlite3")) as newer:
            newer.execute("PRAGMA user_version = 2")
        for name in ("text", "other", "newer"):
            with self.subTest(name=name), self.assertRaises(LibraryError):
                self.library.open(name)


class ReportTests(LibraryCase):
    PAGE = {"url": "https://example.com/1", "title": "T", "text": "garden", "sha256": "a" * 64,
            "engine": "e", "fetched_at": "2026-01-01T01:00:00+01:00"}

    def write(self, **changes):
        path = self.folder / "report.json"
        path.write_text(json.dumps({
            "schema": "goreecloud.search.crawl-report/1", "finished_at": LATE,
            "pages": [self.PAGE], "outcomes": [], **changes}))
        return path

    def test_reading(self):
        outcomes = [{"url": f"https://example.com/{reason}{status}", "reason": reason,
                     "status": status} for reason, status in (
            ("noindex", 200), ("http_error", 404), ("http_error", 410), ("http_error", 500),
            ("transport_failed", 0), ("robots_disallowed", 0), ("extracted", 200))]
        harvest = read_report(self.write(outcomes=outcomes))
        self.assertEqual(harvest.records[0].fetched_at, EARLY)
        self.assertEqual([url.rpartition("/")[2] for url in harvest.withdrawn],
                         ["noindex200", "http_error404", "http_error410"])

    def test_damaged_reports(self):
        for changes in (
            {"schema": "other"}, {"pages": None}, {"pages": [1]}, {"finished_at": "x"},
            {"finished_at": "2026-01-01T00:00:00"}, {"outcomes": [{}]},
            *({"pages": [{**self.PAGE, name: value}]} for name, value in (
                ("url", "file:///etc/passwd"), ("url", "https://EXAMPLE.com/"), ("url", 1),
                ("title", "x" * 301), ("title", None), ("text", ""), ("text", ["x"]),
                ("text", "x" * (128 * 1024 + 1)), ("text", "\ud800"), ("sha256", "A" * 64),
                ("engine", None), ("fetched_at", "yesterday"), ("fetched_at", 5))),
        ):
            with self.subTest(changes=str(changes)[:70]), self.assertRaises(ValueError):
                read_report(self.write(**changes))
        for raw in (b"", b"[]", b"1", b"\xff", b"[" * 100_000):
            (self.folder / "raw.json").write_bytes(raw)
            with self.subTest(raw=raw[:5]), self.assertRaises(ValueError):
                read_report(self.folder / "raw.json")


class CommandTests(LibraryCase):
    def run_command(self, *arguments, typed=None):
        shown = io.StringIO()
        with (contextlib.redirect_stdout(shown), contextlib.redirect_stderr(shown),
              patch("builtins.input", side_effect=[typed])):
            status = main(["--folder", str(self.folder / "library"), *map(str, arguments)])
        return status, shown.getvalue()

    def crawl(self, world, name):
        path = self.folder / name
        with (contextlib.redirect_stderr(io.StringIO()),
              patch("cli.crawl.live_crawler", side_effect=lambda scope, _, address_lookup, **given:
                    world.crawler(scope=scope, **given))):
            crawl_main([f"{SITE}/", "--output", str(path)])
        return path

    def test_from_crawl_to_search_and_back_out(self):
        world = World({f"{SITE}/": article("garden", "/a"), f"{SITE}/a": article("river")})
        status, shown = self.run_command("add", "research", self.crawl(world, "one.json"))
        self.assertEqual((status, "2 added" in shown), (0, True))
        status, shown = self.run_command("search", "research", "river", "record")
        self.assertEqual(status, 0)
        self.assertIn(f"2  river\n    {SITE}/a\n", shown)
        self.assertIn("1 found, 1 shown.", shown)
        world.pages[f"{SITE}/a"] = (404, {}, b"")
        _, shown = self.run_command("add", "research", self.crawl(world, "two.json"))
        self.assertIn("1 unchanged", shown)
        self.assertIn("1 withdrawn", shown)
        self.assertEqual(self.run_command("search", "research", "river")[0], 1)
        self.assertEqual(self.run_command("list"), (0, "research  1 pages\n"))

    def test_managing(self):
        self.open("research", record(1, "garden"), record(2, "river")).close()
        self.assertIn("garden", self.run_command("show", "research", 1)[1])
        status, shown = self.run_command("search", "research", "--json", typed="garden")
        self.assertEqual((status, json.loads(shown)["total"]), (0, 1))
        self.assertEqual(self.run_command("delete", "research", 1)[0], 0)
        self.assertIn("1 pages", self.run_command("verify", "research")[1])
        self.assertEqual(self.run_command("rebuild", "research")[0], 0)
        self.assertEqual(self.run_command("backup", "research", self.folder / "copy")[0], 0)
        self.assertEqual(self.run_command("remove", "research", "--confirm", "other")[0], 2)
        self.assertEqual(self.run_command("list")[1], "research  1 pages\n")
        self.assertEqual(self.run_command("remove", "research", "--confirm", "research")[0], 0)
        status, shown = self.run_command("list")
        self.assertEqual(status, 0)
        self.assertRegex(shown, r"^There are no collections yet\.[^\n]*\n$")

    def test_problems_are_explained_without_a_trace(self):
        self.open("research", record(1, "garden")).close()
        (self.folder / "bad.json").write_text("{}")
        for arguments in (("search", "absent", "x"), ("search", "research", "!"),
                          ("show", "research", 9), ("delete", "research", 9),
                          ("add", "new", self.folder / "bad.json"),
                          ("add", "new", self.folder / "missing.json"),
                          ("backup", "research", self.folder / "bad.json")):
            with self.subTest(arguments=arguments):
                status, shown = self.run_command(*arguments)
                self.assertEqual((status, shown.count("\n")), (2, 1))
        self.assertEqual(list(self.library.names()), ["research"])

    def test_page_text_cannot_control_the_terminal(self):
        self.open("research", record(1, "garden \x1b]0;owned\x07 \x1b[2J \u202e end\nnext",
                                     "Ti\x1b[31mtle")).close()
        for arguments in (("search", "research", "garden"), ("show", "research", 1),
                          ("search", "research", "garden", "--json")):
            shown = self.run_command(*arguments)[1]
            self.assertTrue(all(char.isprintable() or char == "\n" for char in shown))


if __name__ == "__main__":
    unittest.main()
