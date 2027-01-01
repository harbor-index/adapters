import base64
import io
import json
import tomllib
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from babyvision import parity, upstream
from babyvision.adapter import TEMPLATE, BabyVisionAdapter, parity_ids, parse_task_id, task_name
from babyvision.main import main
from babyvision.parity import chat_request, split_instruction

PNG = b"\x89PNG\r\n\x1a\n pixels"
JPEG = b"\xff\xd8\xff\xe0 pixels"
WEBP = b"RIFF\x0f\x00\x00\x00WEBPVP8  pixels"
SUFFIX = "\nThink about the question and give your final answer in \\boxed{Answer} format."
UTILS = 'import regex\n\nLLM_JUDGE_PROMPT = """Q {question}\nR {groundtruth}\nA {modeloutput}\n"""\n'


def run_command(command, *arguments):
    """Return (exit code, output) of one of the two command lines."""
    output = io.StringIO()
    with patch("sys.argv", ["x", *map(str, arguments)]), redirect_stdout(output), redirect_stderr(output):
        try:
            command()
        except SystemExit as e:
            return e.code, output.getvalue()
    return 0, output.getvalue()


def blank(task_id, answer="(4,7)", image="a.png", subtype="Maze", question="Where is it?"):
    return {"taskId": task_id, "type": "Visual Tracking", "subtype": subtype, "image": f"images/{image}",
            "question": question, "ansType": "blank", "options": [], "choiceAns": "null", "blankAns": answer}  # fmt: skip


def choice(task_id, index, options, image="b.jpg"):
    return {"taskId": task_id, "type": "Spatial Perception", "subtype": "3D Views", "image": f"images/{image}",
            "question": "Which one?", "ansType": "choice", "options": options, "choiceAns": index, "blankAns": ""}  # fmt: skip


class AdapterTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.checkout = self.root / "BabyVision"

    def use(self, rows, images=None):
        """Lay out a small upstream checkout and accept its files as the pinned ones."""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("babyvision_data/meta_data.jsonl", "\n".join(json.dumps(r) for r in rows) + "\n")
            for name, data in (images or {"a.png": PNG, "b.jpg": JPEG}).items():
                archive.writestr(f"babyvision_data/images/{name}", data)
        files = {upstream.DATA_ZIP: buffer.getvalue(), upstream.UTILS: UTILS.encode()}
        for name, data in files.items():
            path = self.checkout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        pins = patch.dict(upstream.BLOBS, {name: upstream.git_blob_id(data) for name, data in files.items()})
        pins.start()
        self.addCleanup(pins.stop)

    def generate(self, out="tasks", **options):
        paths = BabyVisionAdapter(self.root / out, checkout=self.checkout, **options).run()
        return [p.name for p in paths]

    def test_prompt_and_answer_follow_upstream(self):
        self.use([blank(445), choice(462, 1, ["left", "right"])])
        first, second = upstream.load_questions(self.checkout)
        self.assertEqual((first.prompt, first.answer), ("Where is it?" + SUFFIX, "(4,7)"))
        self.assertEqual(second.prompt, "Which one?\nChoices:\n(A) left\n(B) right" + SUFFIX)
        self.assertEqual(second.answer, "B")

    def test_task_files(self):
        self.use([blank(445, answer="8−5=3"), choice(462, 0, ["left", "right"])])
        self.assertEqual(self.generate(), ["babyvision-0445", "babyvision-0462"])
        task = self.root / "tasks" / "babyvision-0445"
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["task"]["name"], "unipat-ai/babyvision-0445")
        self.assertEqual(len(config["task"]["authors"]), 30)
        self.assertEqual(config["metadata"]["babyvision_subtype"], "Maze")
        self.assertEqual(config["artifacts"], [{"source": "/app/answer.txt"}])
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        env = {
            "OPENAI_API_KEY": "${OPENAI_API_KEY}",
            "OPENAI_BASE_URL": "${OPENAI_BASE_URL:-https://api.openai.com/v1}",
            "JUDGE_MODEL": "${JUDGE_MODEL:-gpt-5.2-2025-12-11}",
            "RECHECK": "${RECHECK:-true}",
        }
        self.assertEqual(config["verifier"]["env"], env)
        self.assertEqual(config["agent"], {"timeout_sec": 1800.0, "network_mode": "allowlist"})
        for name in ("Dockerfile", "test.sh", "verify.py"):
            self.assertEqual((task / "tests" / name).read_text(), (TEMPLATE / "tests" / name).read_text())
        self.assertEqual((task / "environment" / "image.png").read_bytes(), PNG)
        self.assertIn("COPY image.png /app/image.png", (task / "environment" / "Dockerfile").read_text())
        instruction = (task / "instruction.md").read_text(encoding="utf-8")
        self.assertIn("`/app/image.png`", instruction)
        self.assertIn("Where is it?" + SUFFIX, instruction)
        self.assertIn("\n\\boxed{8−5=3}\n", (task / "solution" / "solve.sh").read_text(encoding="utf-8"))
        reference = json.loads((task / "tests" / "task.json").read_text(encoding="utf-8"))
        self.assertEqual(reference, {"task_id": 445, "question": "Where is it?" + SUFFIX, "answer": "8−5=3"})
        self.assertEqual(
            (task / "tests" / "judge_prompt.txt").read_text(), "Q {question}\nR {groundtruth}\nA {modeloutput}\n"
        )
        self.assertTrue((self.root / "tasks" / "babyvision-0462" / "environment" / "image.jpg").is_file())

    def test_agent_never_gets_the_answer(self):
        self.use([blank(445, answer="reference-xyz")])
        self.generate()
        task = self.root / "tasks" / "babyvision-0445"
        visible = [task / "instruction.md", *(p for p in (task / "environment").rglob("*") if p.is_file())]
        for path in visible:
            self.assertNotIn(b"reference-xyz", path.read_bytes(), path.name)

    def test_files_use_unix_line_endings(self):
        self.use([blank(445)])
        self.generate()
        for path in (self.root / "tasks").rglob("*"):
            if path.is_file() and path.suffix not in (".png", ".jpg"):
                self.assertNotIn(b"\r", path.read_bytes(), path.name)

    def test_image_is_named_by_its_content(self):
        self.use(
            [blank(1), blank(2, image="b.jpg"), blank(3, image="c.jpg")],
            images={"a.png": JPEG, "b.jpg": WEBP, "c.jpg": PNG},
        )
        self.generate()
        for name, data in (
            ("0001/environment/image.jpg", JPEG),
            ("0002/environment/image.webp", WEBP),
            ("0003/environment/image.png", PNG),
        ):
            self.assertEqual((self.root / "tasks" / f"babyvision-{name}").read_bytes(), data)
        self.use([blank(1)], images={"a.png": b"GIF89a pixels"})
        with self.assertRaisesRegex(ValueError, "not PNG, JPEG or WebP"):
            self.generate(overwrite=True)

    def test_limit_counts_selected_tasks(self):
        self.use([blank(i) for i in (3, 1, 2)])
        self.assertEqual(self.generate(limit=2), ["babyvision-0003", "babyvision-0001"])
        self.assertEqual(self.generate(limit=2), [])
        self.assertEqual(self.generate(limit=2, overwrite=True), ["babyvision-0003", "babyvision-0001"])

    def test_wrong_limit_is_refused_before_the_download(self):
        no_cache = patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root / "cache")})
        with no_cache, patch.object(upstream.urllib.request, "urlopen") as download:
            result = run_command(main, "--limit", 0, "--output-dir", self.root / "x")
        self.assertEqual(result, (1, "babyvision: --limit must be at least 1\n"))
        download.assert_not_called()
        self.assertFalse((self.root / "x").exists())

    def test_command_line(self):
        self.use([blank(1), blank(2), blank(3)])
        out = self.root / "tasks"
        common = ["--output-dir", out, "--upstream-dir", self.checkout]
        self.assertEqual(run_command(main, *common, "--limit", 1), (0, f"Wrote 1 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common), (0, f"Wrote 2 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common, "--overwrite", "--agent-network", "public")[0], 0)
        for path in out.iterdir():
            config = tomllib.loads((path / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["agent"]["network_mode"], "public")

    def test_task_ids(self):
        self.use([blank(i) for i in (445, 464, 507)])
        self.assertEqual(
            self.generate(task_ids=["507", "unipat-ai/babyvision-0445"]), ["babyvision-0445", "babyvision-0507"]
        )
        with self.assertRaisesRegex(ValueError, "not in the full split: 9"):
            self.generate(task_ids=["445", "9"])
        with self.assertRaisesRegex(ValueError, "not a BabyVision task ID"):
            parse_task_id("mmstar-0001")

    def test_failed_task_leaves_nothing_behind(self):
        def write_half(adapter, question, judge_prompt, path):
            path.mkdir()
            (path / "task.toml").write_text("version")
            raise RuntimeError

        self.use([blank(445)])
        with patch.object(BabyVisionAdapter, "write_task", write_half), self.assertRaises(RuntimeError):
            self.generate()
        self.assertEqual(list((self.root / "tasks").iterdir()), [])

    def test_failed_move_keeps_the_old_task(self):
        def fail(path, target):
            if path.name == "new":
                raise PermissionError
            return rename(path, target)

        rename = Path.rename
        self.use([blank(445)])
        self.generate()
        old = self.root / "tasks" / "babyvision-0445" / "old.txt"
        old.touch()
        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.generate(overwrite=True)
        self.assertTrue(old.exists())
        self.assertEqual(self.generate(overwrite=True), ["babyvision-0445"])
        self.assertFalse(old.exists())

    def test_leftovers_of_a_killed_run_are_removed(self):
        self.use([blank(445)])
        (self.root / "tasks" / ".partial" / "new").mkdir(parents=True)
        self.generate()
        self.assertEqual([p.name for p in (self.root / "tasks").iterdir()], ["babyvision-0445"])

    def test_parity_draws_from_every_subtype(self):
        self.use([blank(i, subtype="Maze") for i in range(30)] + [blank(i, subtype="Metro map") for i in range(30, 34)])
        questions = upstream.load_questions(self.checkout)
        chosen = parity_ids(questions)
        self.assertEqual(chosen, parity_ids(reversed(questions)))
        self.assertEqual((len(chosen & set(range(30))), len(chosen & set(range(30, 34)))), (3, 1))
        self.assertEqual(set(self.generate(split="parity")), {task_name(i) for i in chosen})

    def test_parity_has_every_mislabeled_image(self):
        images = {"a.png": PNG, "b.jpg": JPEG, "c.JPEG": JPEG, "d.png": JPEG, "e.jpg": WEBP}
        self.use([blank(i) for i in range(30)] + [blank(30 + i, image=name) for i, name in enumerate(images)], images)
        questions = upstream.load_questions(self.checkout)
        self.assertEqual([q.task_id for q in questions if q.mislabeled], [33, 34])
        labeled = [replace(q, mislabeled=False) for q in questions]
        self.assertEqual(parity_ids(questions), parity_ids(labeled) | {33, 34})

    def test_parity_request_is_upstreams(self):
        tricky = "Two parts.\n\nSave your final answer to `/app/answer.txt`, written as `\\boxed{Answer}`.\n\nWhich?"
        self.use([blank(1), blank(2, image="b.jpg", question=tricky)])
        self.generate()
        for name, image, data, question in (
            ("0001", "/app/image.png", PNG, "Where is it?"),
            ("0002", "/app/image.jpg", JPEG, tricky),
        ):
            instruction = (self.root / "tasks" / f"babyvision-{name}" / "instruction.md").read_text(encoding="utf-8")
            self.assertEqual(split_instruction(instruction), (image, question + SUFFIX))
        url = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
        content = [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": tricky + SUFFIX}]
        self.assertEqual(
            chat_request("m", *reversed(split_instruction(instruction)), JPEG),
            {
                "model": "m",
                "messages": [{"role": "user", "content": content}],
                "extra_body": {"reasoning": {"enabled": True}},
            },
        )
        with self.assertRaises(ValueError):
            split_instruction("Look at the image and answer.")

    def test_original_side_gets_the_same_questions(self):
        rows = [blank(i) for i in range(30)]
        self.use(rows)
        folder = self.checkout / "data" / "babyvision_data"
        folder.mkdir()
        (folder / "meta_data.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        path = folder / "parity.jsonl"
        self.assertEqual(run_command(parity.main, "subset", self.checkout), (0, f"Wrote {path}\n"))
        subset = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual({task_name(row["taskId"]) for row in subset}, set(self.generate(split="parity")))
        self.assertTrue(all(row in rows for row in subset))

    def test_changed_upstream_file_is_rejected(self):
        self.use([blank(445)])
        (self.checkout / upstream.UTILS).write_bytes(b"LLM_JUDGE_PROMPT = 'other'")
        with self.assertRaisesRegex(ValueError, "is not the version at commit"):
            self.generate()

    def test_bad_rows_are_rejected(self):
        for rows in ([blank(1, answer="")], [choice(1, 2, ["left", "right"])], [blank(1), blank(1)]):
            self.use(rows)
            with self.assertRaises(ValueError):
                upstream.load_questions(self.checkout)


class MetricsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)

    def write(self, name, value):
        path = self.job / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def finish_job(self, *details):
        """Write the files of a job with one trial for each of these details."""
        self.write("result.json", {"n_total_trials": len(details)})
        common = {"reference": "8−5=3", "answer": "3", "recheck_enabled": True}
        for i, d in enumerate(details, 1):
            self.write(f"trial__{i}/result.json", {"exception_info": None})
            self.write(f"trial__{i}/verifier/details.json", {"task_id": i, **common, **d})

    def test_both_scores_come_from_one_job(self):
        right, refused = {"reward": 1, "upstream_score": 1}, {"reward": 0, "upstream_score": 1}
        self.finish_job(right, refused, {"reward": 0, "upstream_score": 0}, {"reward": 0})  # the last: no answer
        code, output = run_command(parity.main, "metrics", self.job)
        self.assertEqual(code, 0, output)
        changed = {"changed_by_recheck": [{"task": "babyvision-0002", "reference": "8−5=3", "answer": "3"}]}
        scores = {"questions": 4, "upstream_rules": 0.5, "with_recheck": 0.25, "served_models": []}
        self.assertEqual(json.loads(output), {**scores, **changed})
        self.finish_job({**right, "recheck_enabled": False}, right, right, right)
        for i in (1, 2, 3):
            self.write(f"trial__{i}/agent/response.json", {"model": f"m-{i % 2}"})
        result = json.loads(run_command(parity.main, "metrics", self.job)[1])
        self.assertNotIn("with_recheck", result)
        self.assertEqual(result["served_models"], ["m-0", "m-1"])

    def test_unfinished_job_is_refused(self):
        self.finish_job({"reward": 1, "upstream_score": 1}, {"reward": 1, "upstream_score": 1})
        self.write("trial__2/result.json", {"exception_info": {"exception_type": "ApiError"}})
        self.assertRegex(run_command(parity.main, "metrics", self.job)[1], "1 trials ended in an error.*: trial__2")
        self.write("trial__2/result.json", {"exception_info": None})
        (self.job / "trial__2/verifier/details.json").unlink()
        self.assertRegex(run_command(parity.main, "metrics", self.job)[1], "1 trials ended in an error.*: trial__2")
        (self.job / "trial__2/result.json").unlink()
        self.assertRegex(run_command(parity.main, "metrics", self.job)[1], "1 of 2 trials are finished")


if __name__ == "__main__":
    unittest.main()
