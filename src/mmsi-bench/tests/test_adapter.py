"""Tests for generating Harbor task directories from the MMSI-Bench TSV."""

import hashlib
import io
import os
import shutil
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from mmsi_bench import data
from mmsi_bench.adapter import MMSIBenchAdapter, generate, toml_str
from mmsi_bench.main import main
from mmsi_bench.prompt import render_instruction
from tests.fixtures import JPEG, PNG, write_fixture_tsv

TEMPLATE_TESTS = Path(__file__).resolve().parents[1] / "src" / "mmsi_bench" / "task-template" / "tests"

ROWS = [
    {
        "index": 0,
        "images": [JPEG, JPEG + b"1"],
        "question": 'Is the "red" chair\\left of the door?\nOptions: A: yes, B: no, C: maybe, D: unknown',
        "answer": "B",
        "category": "位置关系 cam-cam",
    },
    {
        "index": 1,
        "images": [PNG, JPEG, JPEG + b"x"],
        "question": "How tall is the shelf?\nOptions: A: 1 m, B: 2 m, C: 3 m, D: 4 m",
        "answer": "D",
        "category": "几何属性 measurement",
    },
]


def files(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}


def image_name(position: int, image: bytes, ext: str) -> str:
    """The expected file name: the position and the first 8 hex digits of the image's SHA-256."""
    return f"image-{position}-{hashlib.sha256(image).hexdigest()[:8]}{ext}"


NAMES_0 = [image_name(1, JPEG, ".jpg"), image_name(2, JPEG + b"1", ".jpg")]
NAMES_1 = [image_name(1, PNG, ".png"), image_name(2, JPEG, ".jpg"), image_name(3, JPEG + b"x", ".jpg")]


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.tsv = self.tmp / "fixture.tsv"
        self.md5 = write_fixture_tsv(self.tsv, ROWS)
        self.out = self.tmp / "out"
        patcher = mock.patch.object(data, "TSV_MD5", self.md5)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self._tmp.cleanup()

    def test_task_tree(self):
        self.assertEqual(generate(self.tsv, self.out), ["mmsi-bench-0", "mmsi-bench-1"])
        common = {"task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh",
                  "tests/Dockerfile", "tests/test.sh", "tests/grade.py"}
        self.assertEqual(
            files(self.out / "mmsi-bench-0"),
            common | {f"environment/images/{n}" for n in NAMES_0},
        )
        self.assertEqual(
            files(self.out / "mmsi-bench-1"),
            common | {f"environment/images/{n}" for n in NAMES_1},
        )
        for script in ("solution/solve.sh", "tests/test.sh"):
            self.assertTrue(os.access(self.out / "mmsi-bench-0" / script, os.X_OK), script)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-0", "mmsi-bench-1"])

    def test_task_toml(self):
        generate(self.tsv, self.out, difficulty={0: "easy", 1: "hard"})
        cfg = tomllib.loads((self.out / "mmsi-bench-0" / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["schema_version"], "1.0")
        self.assertEqual(cfg["task"]["name"], "openrobotlab/mmsi-bench-0")
        self.assertEqual(cfg["verifier"]["env"], {"GOLD_LETTER": "B"})
        self.assertEqual(cfg["verifier"]["environment_mode"], "separate")
        self.assertEqual(cfg["verifier"]["environment"]["network_mode"], "no-network")
        self.assertEqual(cfg["metadata"]["category"], "Positional Relationship (Cam.–Cam.)")
        self.assertEqual(cfg["metadata"]["source_index"], 0)
        self.assertEqual(cfg["metadata"]["num_images"], 2)
        self.assertEqual(cfg["metadata"]["difficulty"], "easy")
        cfg1 = tomllib.loads((self.out / "mmsi-bench-1" / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(
            (
                cfg1["task"]["name"],
                cfg1["verifier"]["env"]["GOLD_LETTER"],
                cfg1["metadata"]["num_images"],
                cfg1["metadata"]["difficulty"],
            ),
            ("openrobotlab/mmsi-bench-1", "D", 3, "hard"),
        )

    def test_difficulty_defaults_to_the_packaged_labels(self):
        generate(self.tsv, self.out)
        labels = data.load_difficulty()
        for index in (0, 1):
            cfg = tomllib.loads((self.out / f"mmsi-bench-{index}" / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(cfg["metadata"]["difficulty"], labels[index])

    def test_missing_difficulty_label(self):
        with self.assertRaisesRegex(ValueError, "question 1: no difficulty label"):
            generate(self.tsv, self.out, difficulty={0: "easy"})
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-0"])

    def test_images_byte_identical(self):
        generate(self.tsv, self.out)
        images = self.out / "mmsi-bench-1" / "environment" / "images"
        self.assertEqual((images / NAMES_1[0]).read_bytes(), PNG)
        self.assertEqual((images / NAMES_1[1]).read_bytes(), JPEG)
        self.assertEqual((images / NAMES_1[2]).read_bytes(), JPEG + b"x")

    def test_instruction(self):
        generate(self.tsv, self.out)
        self.assertEqual(
            (self.out / "mmsi-bench-0" / "instruction.md").read_text(encoding="utf-8"),
            render_instruction([f"/app/images/{n}" for n in NAMES_0], ROWS[0]["question"]),
        )

    def test_agent_visible_files_name_neither_the_benchmark_nor_the_question(self):
        # The repo's review checklist (13b): no benchmark name or upstream
        # identifier in agent-visible files or file names.
        tsv = self.tmp / "one.tsv"
        write_fixture_tsv(tsv, [dict(ROWS[1], index=742)])
        generate(tsv, self.out)
        task = self.out / "mmsi-bench-742"
        visible = [task / "instruction.md", *(task / "environment").rglob("*")]
        for path in visible:
            with self.subTest(path=path.name):
                self.assertNotIn("mmsi", path.name.lower())
                self.assertNotIn("742", path.name)
        for path in (task / "instruction.md", task / "environment" / "Dockerfile"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("mmsi", text.lower())
            self.assertNotIn("742", text)

    def test_different_images_of_equal_size_get_different_names(self):
        # Docker can reuse another task's cached file when name, size and
        # modification time match (harbor-framework/harbor#3827).
        tsv = self.tmp / "two.tsv"
        write_fixture_tsv(tsv, [dict(ROWS[0], images=[JPEG + b"1"]), dict(ROWS[1], images=[JPEG + b"2"])])
        generate(tsv, self.out)
        [a] = (self.out / "mmsi-bench-0" / "environment" / "images").iterdir()
        [b] = (self.out / "mmsi-bench-1" / "environment" / "images").iterdir()
        self.assertEqual(a.stat().st_size, b.stat().st_size)
        self.assertNotEqual(a.name, b.name)

    def test_solution(self):
        generate(self.tsv, self.out)
        for task, gold in (("mmsi-bench-0", "B"), ("mmsi-bench-1", "D")):
            solve = (self.out / task / "solution" / "solve.sh").read_text(encoding="utf-8")
            self.assertIn(f"``{gold}``", solve)
            self.assertIn("/logs/artifacts/answer.txt", solve)

    def test_tests_dir_identical_across_tasks(self):
        generate(self.tsv, self.out)
        for name in ("Dockerfile", "test.sh", "grade.py"):
            first = (self.out / "mmsi-bench-0" / "tests" / name).read_bytes()
            self.assertEqual(first, (self.out / "mmsi-bench-1" / "tests" / name).read_bytes(), name)
            self.assertEqual(first, (TEMPLATE_TESTS / name).read_bytes(), name)

    def test_skip_and_overwrite(self):
        generate(self.tsv, self.out)
        edited = self.out / "mmsi-bench-0" / "instruction.md"
        original = edited.read_text(encoding="utf-8")
        edited.write_text("hand edit", encoding="utf-8")
        self.assertEqual(generate(self.tsv, self.out), [])
        self.assertEqual(edited.read_text(encoding="utf-8"), "hand edit")
        self.assertEqual(generate(self.tsv, self.out, overwrite=True), ["mmsi-bench-0", "mmsi-bench-1"])
        self.assertEqual(edited.read_text(encoding="utf-8"), original)

    def test_interrupted_write_leaves_no_partial_dir(self):
        real_copytree = shutil.copytree
        calls = []

        def flaky(*args, **kwargs):
            calls.append(args)
            if len(calls) == 2:
                raise OSError("disk full")
            return real_copytree(*args, **kwargs)

        with mock.patch("shutil.copytree", side_effect=flaky):
            with self.assertRaises(OSError):
                generate(self.tsv, self.out)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-0"])
        self.assertIn("tests/grade.py", files(self.out / "mmsi-bench-0"))
        (self.out / ".mmsi-bench-5.tmp-x").mkdir()
        generate(self.tsv, self.out)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-0", "mmsi-bench-1"])

    def test_task_ids_and_limit(self):
        self.assertEqual(generate(self.tsv, self.tmp / "a", task_ids=["1"]), ["mmsi-bench-1"])
        self.assertEqual(sorted(p.name for p in (self.tmp / "a").iterdir()), ["mmsi-bench-1"])
        self.assertEqual(generate(self.tsv, self.tmp / "b", task_ids=["mmsi-bench-0", "1"], limit=1), ["mmsi-bench-0"])
        for bad in (["mmsi-bench-77"], ["foo"]):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, bad[0]):
                    generate(self.tsv, self.tmp / "c", task_ids=bad)
                self.assertFalse((self.tmp / "c").exists() and any((self.tmp / "c").iterdir()))

    def test_task_ids_decode_only_the_selected_questions(self):
        real, calls = data.base64.b64decode, []

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        with mock.patch.object(data.base64, "b64decode", counting):
            self.assertEqual(generate(self.tsv, self.out, task_ids=["1"]), ["mmsi-bench-1"])
        self.assertEqual(len(calls), len(ROWS[1]["images"]))

    def test_adapter_class_runs_selected_tasks(self):
        adapter = MMSIBenchAdapter(output_dir=self.out, tsv=self.tsv, task_ids=["1"])
        self.assertEqual(adapter.run(), ["mmsi-bench-1"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-1"])

    def test_toml_str(self):
        for s in ('say "hi"', "back\\slash", "new\nline", "tab\there", "nul\x00", "del\x7f", "Obj.–Obj.", "emoji \U0001F600"):
            with self.subTest(s=s):
                self.assertEqual(tomllib.loads(f"x = {toml_str(s)}")["x"], s)

    def test_main_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--output-dir", str(self.out), "--tsv", str(self.tsv), "--limit", "1"]), 0)
        self.assertIn("Wrote 1 task(s)", out.getvalue())
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-0"])
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            main(["--output-dir", str(self.out), "--tsv", str(self.tsv), "--task-ids", "mmsi-bench-77"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("mmsi-bench-77", err.getvalue())

    def test_main_split_parity_writes_only_the_parity_questions(self):
        ids_file = self.tmp / "parity_subset.txt"
        ids_file.write_text("1\n", encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(data, "PARITY_FILE", ids_file), redirect_stdout(out):
            self.assertEqual(main(["--output-dir", str(self.out), "--tsv", str(self.tsv), "--split", "parity"]), 0)
        self.assertIn("Wrote 1 task(s)", out.getvalue())
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-1"])

    def test_main_split_full_writes_every_question(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--output-dir", str(self.out), "--tsv", str(self.tsv), "--split", "full"]), 0)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mmsi-bench-0", "mmsi-bench-1"])

    def test_main_split_parity_refuses_task_ids(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            main(["--output-dir", str(self.out), "--tsv", str(self.tsv), "--split", "parity", "--task-ids", "0"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("--task-ids cannot be used with --split parity", err.getvalue())
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
