"""Tests for reading the pinned official MMSI-Bench TSV and difficulty labels."""

import hashlib
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from mmsi_bench import data
from mmsi_bench.data import Question
from tests.fixtures import JPEG, PNG, write_fixture_tsv

ROWS = [
    {
        "index": 0,
        "images": [JPEG, JPEG + b"2"],
        "question": "Which way?\nOptions: A: left, B: right, C: up, D: down",
        "answer": "C",
        "category": "多步推理",
    },
    {
        "index": 1,
        "images": [JPEG, PNG],
        "question": "How far?",
        "answer": "A",
        "category": "运动感知 camera",
    },
]


class ParitySubsetTests(unittest.TestCase):
    def test_packaged_parity_subset_has_100_questions(self):
        ids = data.load_parity_ids()
        self.assertEqual(len(ids), 100)
        self.assertEqual(ids, sorted(set(ids)))
        self.assertTrue(all(0 <= i < 1000 for i in ids))

    def test_load_parity_ids_reads_one_index_per_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ids.txt"
            path.write_text("3\n10\n", encoding="utf-8")
            self.assertEqual(data.load_parity_ids(path), [3, 10])

    def test_load_parity_ids_reads_the_file_constant_at_call_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ids.txt"
            path.write_text("7\n", encoding="utf-8")
            with mock.patch.object(data, "PARITY_FILE", path):
                self.assertEqual(data.load_parity_ids(), [7])


class DataTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def fixture(self, rows=ROWS, name="fixture.tsv"):
        path = self.tmp / name
        return path, write_fixture_tsv(path, rows)

    def test_iter_questions_parses_rows(self):
        path, _ = self.fixture()
        self.assertEqual(
            list(data.iter_questions(path)),
            [
                Question(0, "Which way?\nOptions: A: left, B: right, C: up, D: down", "C", "MSR", (JPEG, JPEG + b"2")),
                Question(1, "How far?", "A", "Motion (Cam.)", (JPEG, PNG)),
            ],
        )

    def test_unknown_category_raises(self):
        path, _ = self.fixture([{**ROWS[0], "category": "foo"}])
        with self.assertRaisesRegex(ValueError, "foo"):
            list(data.iter_questions(path))

    def test_bad_answer_raises(self):
        path, _ = self.fixture([{**ROWS[0], "answer": "E"}])
        with self.assertRaises(ValueError):
            list(data.iter_questions(path))

    def test_image_ext(self):
        self.assertEqual(data.image_ext(JPEG), ".jpg")
        self.assertEqual(data.image_ext(PNG), ".png")
        with self.assertRaises(ValueError):
            data.image_ext(b"GIF89a")

    def test_ensure_tsv_checks_given_file(self):
        path, md5 = self.fixture()
        cache = self.tmp / "cache"
        self.assertEqual(data.ensure_tsv(path, cache, md5=md5), path)
        with self.assertRaisesRegex(ValueError, "0" * 32):
            data.ensure_tsv(path, cache, md5="0" * 32)

    def test_ensure_tsv_reads_md5_constant_at_call_time(self):
        path, md5 = self.fixture()
        with mock.patch.object(data, "TSV_MD5", md5):
            self.assertEqual(data.ensure_tsv(path, self.tmp / "cache"), path)

    def test_ensure_tsv_downloads_and_caches(self):
        src, md5 = self.fixture()
        cache = self.tmp / "cache"
        got = data.ensure_tsv(None, cache, url=src.as_uri(), md5=md5)
        self.assertEqual(got, cache / "MMSI_bench.tsv")
        self.assertEqual(got.read_bytes(), src.read_bytes())
        self.assertEqual(sorted(p.name for p in cache.iterdir()), ["MMSI_bench.tsv"])
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no download expected")):
            self.assertEqual(data.ensure_tsv(None, cache, url=src.as_uri(), md5=md5), got)

    def test_ensure_tsv_bad_download_leaves_nothing(self):
        src, _ = self.fixture()
        cache = self.tmp / "cache"
        with self.assertRaises(ValueError):
            data.ensure_tsv(None, cache, url=src.as_uri(), md5="0" * 32)
        self.assertEqual(list(cache.iterdir()) if cache.exists() else [], [])

    @unittest.skipUnless(os.environ.get("MMSI_TSV"), "Set MMSI_TSV to the official TSV to run")
    def test_real_tsv(self):
        indices, answers, exts, categories = [], Counter(), Counter(), set()
        for q in data.iter_questions(Path(os.environ["MMSI_TSV"])):
            indices.append(q.index)
            answers[q.answer] += 1
            categories.add(q.category)
            exts.update(data.image_ext(b) for b in q.images)
        self.assertEqual(indices, list(range(1000)))
        self.assertEqual(answers, {"A": 265, "B": 250, "C": 255, "D": 230})
        self.assertEqual(exts, {".jpg": 2402, ".png": 148})
        self.assertEqual(categories, set(data.CATEGORY_EN.values()))

    def test_difficulty_labels(self):
        labels = data.load_difficulty()
        self.assertEqual(sorted(labels), list(range(1000)))
        self.assertEqual(Counter(labels.values()), {"easy": 334, "medium": 333, "hard": 333})

    def test_difficulty_comes_from_the_tsv_revision(self):
        source = json.loads(data.DIFFICULTY_FILE.read_text(encoding="utf-8"))["source"]
        self.assertEqual(source, data.TSV_URL.removesuffix(data.TSV_NAME) + "MMSI_Bench.parquet")

    @unittest.skipUnless(os.environ.get("MMSI_PARQUET"), "Set MMSI_PARQUET to the dataset's parquet file to run")
    def test_difficulty_matches_the_parquet(self):
        import pyarrow.parquet as pq

        path = Path(os.environ["MMSI_PARQUET"])
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(data.CHUNK), b""):
                digest.update(chunk)
        self.assertEqual(digest.hexdigest(), json.loads(data.DIFFICULTY_FILE.read_text(encoding="utf-8"))["sha256"])
        table = pq.read_table(path, columns=["id", "difficulty"]).to_pydict()
        self.assertEqual(dict(zip(table["id"], table["difficulty"])), data.load_difficulty())

    @unittest.skipUnless(
        os.environ.get("MMSI_PARQUET") and os.environ.get("MMSI_TSV"),
        "Set MMSI_PARQUET and MMSI_TSV to run",
    )
    def test_parquet_ids_are_tsv_indices(self):
        import pyarrow.parquet as pq

        cols = ["id", "question", "answer", "question_type"]
        table = pq.read_table(Path(os.environ["MMSI_PARQUET"]), columns=cols).to_pydict()
        parquet = {i: (q, a, c) for i, q, a, c in zip(*(table[c] for c in cols))}
        tsv = {q.index: (q.question, q.answer, q.category) for q in data.iter_questions(Path(os.environ["MMSI_TSV"]))}
        self.assertEqual(parquet, tsv)


if __name__ == "__main__":
    unittest.main()
