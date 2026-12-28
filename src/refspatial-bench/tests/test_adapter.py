"""Small offline tests. Run with uv run python -m unittest discover -s tests."""
import io
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from refspatial_bench import adapter


def png(mode, color):
    img = Image.new(mode, (4, 3), color)
    if mode == "L":
        img.putpixel((2, 1), 3)  # Upstream considers every nonzero value valid.
    output = io.BytesIO()
    img.save(output, "PNG")
    return {"bytes": output.getvalue()}


def example(index=0):
    return adapter.Example("location", {
        "id": index, "prompt": "Point at {the target}.", "suffix": "Write a point.",
        "image": png("RGB", "red"), "mask": png("L", 0), "step": 3,
    }, unseen_id=0)


class OfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.item = example()
        self.task = self.root / self.item.task_id
        self.grade = runpy.run_path(str(adapter.TEMPLATE / "tests/grade.py"))

    def build(self, **kwargs):
        with patch.object(adapter, "examples", return_value=[self.item, example(1)]):
            return adapter.RefspatialBenchAdapter(self.root, self.root, **kwargs).run()

    def test_image_prompt_and_private_annotation(self):
        self.assertEqual(self.build(limit=1), [self.item.task_id])
        env = self.task / "environment"
        self.assertEqual({p.name for p in env.iterdir()}, {"Dockerfile", "scene.png"})
        self.assertEqual((env / "scene.png").read_bytes(), self.item.row["image"]["bytes"])
        text = (self.task / "instruction.md").read_text("utf8")
        self.assertIn("Point at {the target}. Write a point.", text)
        config = tomllib.loads((self.task / "task.toml").read_text("utf8"))
        self.assertEqual(config["task"]["name"], f"baai/{self.item.task_id}")
        self.assertEqual(len(config["task"]["authors"]), 11)
        self.assertIn({"name": "Shanghang Zhang"}, config["task"]["authors"])
        self.assertNotIn("network_mode", config["environment"])
        self.assertEqual(config["agent"]["network_mode"], "allowlist")
        self.assertEqual(config["agent"]["allowed_hosts"], [])
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        self.assertEqual(config["verifier"]["environment"]["network_mode"], "no-network")
        self.assertTrue(config["metadata"]["unseen"])
        self.assertEqual(config["artifacts"], ["/workspace/answer.txt"])
        self.assertTrue((self.task / "tests/Dockerfile").is_file())
        self.assertNotIn(b"\r", (self.task / "tests/test.sh").read_bytes())
        self.assertEqual(self.grade["grade"](self.task / "solution/point.txt",
                                             self.task / "tests/target.bin"), 1.0)

    def test_multi_point_and_box(self):
        mask = bytes([0] * 6 + [1] + [0] * 5)
        for answer, expected in [
            ("[(0.625, 0.5)]", 1), ("(2,1)", 1), ("(1,1)", 0),
            ("(1.0, 0.5)", 0), ("(2,1),(-2,1)", 0.5),
            ("(2,1) (0,1) (2,1)", 2/3), ("(0,0,1,1)", 1/12),
            ("(-1,0,1,1)", 1/24), ("(1,1,0,0)", 0),
            ("[0.625,0.5]", 0), ("", 0),
        ]:
            with self.subTest(answer=answer):
                self.assertEqual(self.grade["score"](answer, 4, 3, mask), expected)

    def test_parity_weights_answers_equally(self):
        stats = Path(__file__).parents[1] / "parity" / "ds_stats.py"
        summarize = runpy.run_path(str(stats))["summarize_answers"]
        mask = bytes([0] * 6 + [1] + [0] * 5)

        def answer(hits, misses):
            text = " ".join(["(2,1)"] * hits + ["(0,1)"] * misses)
            return {"text": text, "score": self.grade["score"](text, 4, 3, mask),
                    "valid": bool(text)}

        # Placement 020, round 1 had 9/10 vs 0/4. A second, single-point
        # answer reverses the ranking if points are pooled (9/11 vs 1/5).
        rows = [
            {"subset": "Placement", "original": answer(9, 1), "harbor": answer(0, 4)},
            {"subset": "Placement", "original": answer(0, 1), "harbor": answer(1, 0)},
            {"subset": "Location", "original": answer(0, 0), "harbor": answer(0, 0)},
        ]
        for side, expected, placement in [("original", 0.3, 0.45), ("harbor", 1/3, 0.5)]:
            with self.subTest(side=side):
                result = summarize(rows, side)
                self.assertAlmostEqual(result["mean"], expected)
                self.assertEqual(result["valid"], 2)
                self.assertEqual(result["by_subset"], {"Location": 0, "Placement": placement})

    def test_truncated_tuples(self):
        self.build(limit=1)
        # Bound the subprocess so a regression fails without hanging the suite.
        answer = self.root / "answer.txt"
        annotation = self.task / "tests/target.bin"
        script = self.task / "tests/grade.py"
        for count, prefix, reward in [(18, "", "0.0"), (400, "", "0.0"),
                                      (400, "(2, 1) ", "1.0")]:
            with self.subTest(count=count, prefix=prefix):
                answer.write_text(prefix + "(" + ", ".join(["123"] * count), encoding="utf8")
                result = subprocess.run(
                    [sys.executable, "-I", "-c",
                     "import runpy,sys; from pathlib import Path; "
                     "grade=runpy.run_path(sys.argv[1])['grade']; "
                     "print(grade(Path(sys.argv[2]), Path(sys.argv[3])))",
                     str(script), str(answer), str(annotation)],
                    timeout=5, check=True, capture_output=True, text=True,
                )
                self.assertEqual(result.stdout.strip(), reward)

    def test_decimal_syntax(self):
        matches = self.grade["TUPLES"].findall(
            "(-3,+12.) (.5,0.1) (4.25,\n-5.) (1, 2, +3,4) (1.,)"
        )
        self.assertEqual(matches, ["-3,+12.", "4.25,\n-5.", "1, 2, +3,4"])

    @unittest.skipUnless(shutil.which("sh"), "requires a POSIX shell")
    def test_reward_published_only_after_success(self):
        self.build(limit=1)
        script = (self.task / "tests/test.sh").read_text("utf8")
        script = script.replace("/logs/verifier/", "./").replace("/tests/grade.py", "grade.py")
        scorer = self.root / "grade.py"
        for program in ("print(1); raise ValueError('invalid mask')", "pass"):
            scorer.write_text(program, encoding="utf8")
            result = subprocess.run(["sh", "-c", script], cwd=self.root,
                                    timeout=10, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((self.root / "reward.txt").exists())
            self.assertFalse(list(self.root.glob(".reward.*")))
        scorer.write_text("print(0.0)", encoding="utf8")
        subprocess.run(["sh", "-c", script], cwd=self.root, timeout=10, check=True)
        self.assertEqual((self.root / "reward.txt").read_text("utf8").strip(), "0.0")
        self.assertFalse(list(self.root.glob(".reward.*")))

    def test_bad_submission(self):
        self.build(limit=1)
        answer = self.root / "answer.txt"
        annotation = self.task / "tests/target.bin"
        self.assertEqual(self.grade["grade"](answer, annotation), 0)
        for payload in (b"", b"\xff(2,1)", b"(2,1)" + b"x" * 65536):
            answer.write_bytes(payload)
            self.assertEqual(self.grade["grade"](answer, annotation), 0)

    def test_id_filter_and_overwrite(self):
        wanted = example(1).task_id
        self.assertEqual(self.build(task_ids=[wanted]), [wanted])
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertFalse(self.task.exists())
        self.assertEqual(self.build(overwrite=True), [self.item.task_id, wanted])
        other = self.task / "task.toml"
        other.write_text('[task]\nname = "other/task"\n', encoding="utf8")
        with self.assertRaises(ValueError):
            self.build(overwrite=True)
        self.assertIn("other/task", other.read_text("utf8"))

    def test_invalid_request_and_cache(self):
        for opts in ({"split": "other"}, {"limit": 0}, {"task_ids": ["missing"]}):
            with self.assertRaises(ValueError):
                self.build(**opts)
        (self.root / "location.parquet").write_bytes(b"bad download")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            adapter.read_rows(self.root, "location")
