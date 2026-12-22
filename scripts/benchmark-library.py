"""Measure a collection of synthetic documents: python scripts/benchmark-library.py [COUNT]

Run from the repository root with the same PYTHONPATH as the tests. It works in
a temporary folder, needs about 1 GiB for 100,000 documents, and uses no network.
"""
import itertools
import random
import sys
import tempfile
import time
from hashlib import sha256
from pathlib import Path

from library.records import Harvest, Record
from library.store import Library

SEED = 20261222
BATCH = 1_000
NOW = "2026-01-01T00:00:00+00:00"


def words():
    """Return 50,000 invented words and weights shaped like natural language."""
    rng = random.Random(SEED)
    syllables = [a + b for a in "bdfgklmnprstvz" for b in "aeiou"]
    made = dict.fromkeys("".join(rng.choices(syllables, k=rng.randint(2, 5)))
                         for _ in range(70_000))
    vocabulary = list(made)[:50_000]
    return vocabulary, list(itertools.accumulate(
        1 / (rank + 2.7) ** 1.05 for rank in range(len(vocabulary))))


def records(count, vocabulary, weights):
    rng = random.Random(SEED + 1)
    for number in range(count):
        length = min(6_000, max(30, int(rng.lognormvariate(5.6, 0.8))))
        chosen = rng.choices(vocabulary, cum_weights=weights, k=length + 8)
        text = " ".join(chosen[8:])
        yield Record(f"https://example.com/{number}", " ".join(chosen[:8]), text,
                     sha256(text.encode()).hexdigest(), "synthetic", NOW)


def queries(vocabulary):
    rng = random.Random(SEED + 2)

    def pick(low, high):
        return vocabulary[rng.randrange(low, high)]
    return {
        "one very common word": [vocabulary[rank] for rank in range(20)] * 5,
        "one common word": [pick(20, 300) for _ in range(100)],
        "one rare word": [pick(5_000, 50_000) for _ in range(100)],
        "two words": [f"{pick(0, 300)} {pick(20, 3_000)}" for _ in range(100)],
        "three words": [f"{pick(0, 300)} {pick(20, 3_000)} {pick(20, 3_000)}"
                        for _ in range(100)],
        "phrase of common words": [f'"{pick(0, 60)} {pick(0, 60)}"' for _ in range(100)],
        "common word beginning": [f"{pick(0, 300)[:4]}*" for _ in range(100)],
        "common without another": [f"{pick(0, 100)} -{pick(0, 100)}" for _ in range(100)],
    }


def show(name, times):
    times.sort()
    print(f"{name:26} median {times[len(times) // 2]:6.1f} ms   "
          f"p95 {times[int(len(times) * 0.95) - 1]:6.1f} ms   longest {times[-1]:6.1f} ms")


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
    vocabulary, weights = words()
    with tempfile.TemporaryDirectory() as folder:
        library = Library(Path(folder) / "library")
        with library.open("benchmark", create=True) as collection:
            source = records(count, vocabulary, weights)
            spent = 0.0
            while batch := tuple(itertools.islice(source, BATCH)):
                started = time.perf_counter()
                collection.add(Harvest(batch, (), NOW))
                spent += time.perf_counter() - started
            size = (Path(folder) / "library/benchmark.sqlite3").stat().st_size
            print(f"{len(collection)} documents stored and indexed in {spent:.0f} s; "
                  f"file {size / 2**20:.0f} MiB")
            everything = []
            for name, group in queries(vocabulary).items():
                times = []
                for query in group:
                    started = time.perf_counter()
                    collection.search(query)
                    times.append((time.perf_counter() - started) * 1_000)
                everything += times
                show(name, times)
            show("all searches", everything)
            started = time.perf_counter()
            collection.delete(count // 2)
            print(f"one page deleted for good in {time.perf_counter() - started:.1f} s")
            started = time.perf_counter()
            collection.delete(count // 2 + 1)
            print(f"the next page in {time.perf_counter() - started:.1f} s")
            started = time.perf_counter()
            collection.rebuild()
            print(f"index rebuilt in {time.perf_counter() - started:.0f} s")


if __name__ == "__main__":
    main()
