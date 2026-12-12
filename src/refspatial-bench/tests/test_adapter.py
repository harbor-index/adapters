"""Small offline tests. Run with uv run python -m unittest discover -s tests."""
import io
import runpy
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
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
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
