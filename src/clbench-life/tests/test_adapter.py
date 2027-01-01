import hashlib
import http.client
import io
import json
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from clbench_life import adapter, parity, upstream
from clbench_life.adapter import (
    EXCLUDED_TASKS,
    TEMPLATE,
    CLBenchLifeAdapter,
    load_replies,
    parity_ids,
    task_name,
)
from clbench_life.main import main
from clbench_life.parity import read_messages, write_original_subset

ASK = "Notes {task_id}\r\nline two\n\n<|TASK|>\n\nWho pays?"


def run_command(command, *arguments):
    """Return (exit code, output) of one of the two command lines."""
    output = io.StringIO()
    with patch("sys.argv", ["x", *map(str, arguments)]), redirect_stdout(output), redirect_stderr(output):
        try:
            command()
        except SystemExit as e:
            return e.code, output.getvalue()
    return 0, output.getvalue()


def uuid(number):
    return f"{number:08x}-34d1-b0cc-1a7e-0123456789ab"


def row(number, subcategory="Game Logs", messages=None, rubrics=("The response should say “Ann”.\r\n", "Be brief.")):
    return {
        "messages": messages or [{"role": "user", "content": ASK}],
        "rubrics": list(rubrics),
        "metadata": {
            "task_id": uuid(number),
            "context_category": "Behavioral Records & Activity Trails",
            "context_subcategory": subcategory,
        },
    }


class AdapterTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.upstream = self.root / "upstream"

    def use(self, rows):
        """Write a small upstream file, accept it as the pinned one, and give each task a reply."""
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
        self.upstream.mkdir(exist_ok=True)
        (self.upstream / upstream.DATA).write_bytes(data)
        replies = self.root / "replies.jsonl"
        lines = [json.dumps({"task_id": r["metadata"]["task_id"], "reply": "Ann pays – 5 €."}) for r in rows]
        replies.write_text("\n".join(lines) + "\n", encoding="utf-8")
        for pin in (
            patch.dict(upstream.SHA256, {upstream.DATA: hashlib.sha256(data).hexdigest()}),
            patch.object(adapter, "load_replies", lambda: load_replies(replies)),
        ):
            pin.start()
            self.addCleanup(pin.stop)

    def generate(self, out="tasks", **options):
        paths = CLBenchLifeAdapter(self.root / out, upstream_dir=self.upstream, **options).run()
        return [p.name for p in paths]

    def test_task_files(self):
        self.use([row(1)])
        self.assertEqual(self.generate(), ["clbench-life-00000001"])
        task = self.root / "tasks" / "clbench-life-00000001"
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["task"]["name"], "tencent/clbench-life-00000001")
        self.assertEqual(len(config["task"]["authors"]), 38)
        self.assertEqual(config["task"]["keywords"][2], "game-logs")
        self.assertEqual(config["metadata"]["clbench_life_id"], uuid(1))
        self.assertEqual(config["metadata"]["context_category"], "Behavioral Records & Activity Trails")
        self.assertEqual((config["metadata"]["messages"], config["metadata"]["rubrics"]), (1, 2))
        self.assertEqual(config["artifacts"], [{"source": "/app/answer.md"}])
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        env = {
            "OPENAI_API_KEY": "${OPENAI_API_KEY}",
            "OPENAI_BASE_URL": "${OPENAI_BASE_URL:-https://api.openai.com/v1}",
            "JUDGE_MODEL": "${JUDGE_MODEL:-gpt-5.1-2025-11-13}",
            "JUDGE_REASONING_EFFORT": "${JUDGE_REASONING_EFFORT:-high}",
            "TAMPERING_CHECK": "${TAMPERING_CHECK:-true}",
            "ORACLE_MODE": "${ORACLE_MODE:-false}",
        }
        self.assertEqual(config["verifier"]["env"], env)
        self.assertEqual(config["agent"], {"timeout_sec": 1800.0, "network_mode": "allowlist"})
        for name in adapter.COPIED:
            self.assertEqual((task / name).read_bytes(), (TEMPLATE / name).read_bytes().replace(b"\r\n", b"\n"), name)
        reply = (task / "solution" / "answer.md").read_bytes()
        self.assertEqual(reply.decode("utf-8"), "Ann pays – 5 €.")
        self.assertEqual(
            json.loads((task / "tests" / "task.json").read_text(encoding="utf-8")),
            {
                "task_id": uuid(1),
                "rubrics": ["The response should say “Ann”.\r\n", "Be brief."],
                "reference_sha256": hashlib.sha256(reply).hexdigest(),
            },
        )

    def test_conversation_is_kept_byte_for_byte(self):
        contents = [ASK, "She does.\n\n", "{message_list}\r\nReally – 😀?"]
        messages = [{"role": r, "content": c} for r, c in zip(("user", "assistant", "user"), contents, strict=True)]
        self.use([row(1, messages=messages)])
        self.generate()
        task = self.root / "tasks" / "clbench-life-00000001"
        folder = task / "environment" / "messages"
        names = ["01_user.md", "02_assistant.md", "03_user.md"]
        self.assertEqual(sorted(p.name for p in folder.iterdir()), names)
        self.assertEqual([(folder / n).read_bytes().decode("utf-8") for n in names], contents)
        self.assertEqual(read_messages(folder), messages)
        listed = "\n".join(f"{i}. `/app/messages/{name}`" for i, name in enumerate(names, 1))
        self.assertIn(f"\n\n{listed}\n\n", (task / "instruction.md").read_text(encoding="utf-8"))

    def test_ten_messages_stay_in_order(self):
        messages = [{"role": "assistant" if i % 2 else "user", "content": f"message {i}"} for i in range(11)]
        self.use([row(1, messages=messages)])
        self.generate()
        folder = self.root / "tasks" / "clbench-life-00000001" / "environment" / "messages"
        self.assertEqual(read_messages(folder), messages)
        (folder / "10_assistant.md").unlink()
        with self.assertRaisesRegex(ValueError, "not complete"):
            read_messages(folder)

    def test_agent_never_gets_rubrics_or_the_reply(self):
        self.use([row(1, rubrics=["secret rubric"])])
        self.generate()
        task = self.root / "tasks" / "clbench-life-00000001"
        for path in [task / "instruction.md", *(p for p in (task / "environment").rglob("*") if p.is_file())]:
            for secret in (b"secret rubric", b"Ann pays"):
                self.assertNotIn(secret, path.read_bytes(), path.name)

    def test_limit_counts_selected_tasks(self):
        self.use([row(i) for i in (3, 1, 2)])
        first = ["clbench-life-00000003", "clbench-life-00000001"]
        self.assertEqual(self.generate(limit=2), first)
        self.assertEqual(self.generate(limit=2), [])
        self.assertEqual(self.generate(limit=2, overwrite=True), first)

    def test_wrong_limit_is_refused_before_the_download(self):
        no_cache = patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root / "cache")})
        with no_cache, patch.object(upstream.urllib.request, "urlopen") as download:
            for limit in (0, -1):
                message = "clbench-life: --limit must be at least 1\n"
                self.assertEqual(run_command(main, "--limit", limit, "--output-dir", self.root / "x"), (1, message))
        download.assert_not_called()
        self.assertFalse((self.root / "x").exists())

    def test_task_ids(self):
        self.use([row(i) for i in (1, 2, 3, 4)])
        self.assertEqual(
            self.generate(task_ids=["tencent/clbench-life-00000004", uuid(1), "clbench-life-00000002"]),
            ["clbench-life-00000001", "clbench-life-00000002", "clbench-life-00000004"],
        )
        with self.assertRaisesRegex(ValueError, "not in the full split: clbench-life-9, 00000001"):
            self.generate(task_ids=[uuid(1), "clbench-life-9", "00000001"])

    def test_command_line(self):
        self.use([row(1), row(2), row(3)])
        out = self.root / "tasks"
        common = ["--output-dir", out, "--upstream-dir", self.upstream]
        self.assertEqual(run_command(main, *common, "--limit", 1), (0, f"Wrote 1 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common), (0, f"Wrote 2 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common, "--overwrite"), (0, f"Wrote 3 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common, "--overwrite", "--agent-network", "public")[0], 0)
        for path in out.iterdir():
            config = tomllib.loads((path / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["agent"]["network_mode"], "public")
        self.assertEqual(run_command(main, *common, "--split", "parity", "--task-ids", uuid(9))[0], 1)
        subset = self.root / "parity.jsonl"
        written = run_command(parity.main, "subset", subset, "--upstream-dir", self.upstream)
        self.assertEqual(written, (0, f"Wrote 3 tasks to {subset}\n"))

    def test_broken_download_is_reported(self):
        self.use([row(1)])
        broken = patch.object(upstream.urllib.request, "urlopen", side_effect=http.client.IncompleteRead(b""))
        with broken, patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root / "cache")}):
            for command, arguments in ((main, ["--output-dir", self.root / "x"]), (parity.main, ["subset", "x"])):
                code, message = run_command(command, *arguments)
                self.assertEqual(code, 1)
                self.assertIn("could not download CL-bench Life.jsonl", message)

    def test_failed_task_leaves_nothing_behind(self):
        def write_half(adapter, task, reply, path):
            path.mkdir()
            (path / "task.toml").write_text("version")
            raise RuntimeError

        self.use([row(1)])
        with patch.object(CLBenchLifeAdapter, "write_task", write_half), self.assertRaises(RuntimeError):
            self.generate()
        self.assertEqual(list((self.root / "tasks").iterdir()), [])

    def test_failed_move_keeps_the_old_task(self):
        def fail(path, target):
            if path.name == "new":
                raise PermissionError
            return rename(path, target)

        rename = Path.rename
        self.use([row(1)])
        self.generate()
        old = self.root / "tasks" / "clbench-life-00000001" / "old.txt"
        old.touch()
        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.generate(overwrite=True)
        self.assertTrue(old.exists())
        self.assertEqual(self.generate(overwrite=True), ["clbench-life-00000001"])
        self.assertFalse(old.exists())

    def test_leftovers_of_a_killed_run_are_removed(self):
        self.use([row(1)])
        (self.root / "tasks" / ".partial" / "new").mkdir(parents=True)
        self.generate()
        self.assertEqual([p.name for p in (self.root / "tasks").iterdir()], ["clbench-life-00000001"])

    def test_tasks_with_contradicting_rubrics_are_left_out(self):
        self.use([row(i) for i in range(1, 8)])
        kept = [task_name(uuid(i)) for i in (1, 4, 5, 6, 7)]
        with patch.object(adapter, "EXCLUDED_TASKS", {uuid(2), uuid(3)}):
            self.assertEqual(self.generate("full"), kept)
            self.assertEqual(self.generate("parity", split="parity"), kept)
            self.assertEqual(len(self.generate("upstream", split="upstream")), 7)
            with self.assertRaisesRegex(ValueError, f"not in the full split: {uuid(2)}"):
                self.generate(task_ids=[uuid(2)])

    def test_parity_draws_from_every_subcategory(self):
        self.use([row(i) for i in range(30)] + [row(i, "Private Conversations") for i in range(30, 60)])
        tasks = upstream.load_tasks(self.upstream)
        chosen = parity_ids(tasks)
        self.assertEqual(chosen, parity_ids(reversed(tasks)))
        self.assertEqual([len(chosen & {uuid(i) for i in part}) for part in (range(30), range(30, 60))], [5, 5])
        self.assertEqual(set(self.generate(split="parity")), {task_name(i) for i in chosen})
        # One more excluded task is replaced by one other, and the rest stay.
        gone = min(chosen)
        with patch.object(adapter, "EXCLUDED_TASKS", {gone}):
            now = parity_ids(tasks)
        self.assertEqual((chosen - now, len(now)), ({gone}, 10))

    def test_tasks_from_another_split_or_version_are_reported(self):
        self.use([row(1), row(2), row(3)])
        self.generate()
        common = ["--output-dir", self.root / "tasks", "--upstream-dir", self.upstream, "--limit", 1]
        self.assertEqual(run_command(main, *common)[1].count("\n"), 1)
        with patch.object(adapter, "EXCLUDED_TASKS", {uuid(2), uuid(3)}):
            code, output = run_command(main, *common)
        self.assertEqual(code, 0)
        self.assertIn("has 2 tasks that are not in the full split, for example\nclbench-life-00000002.", output)

    def test_original_side_gets_the_same_tasks(self):
        rows = [row(i) for i in range(30)]
        self.use(rows)
        subset = self.root / "parity.jsonl"
        self.assertEqual(write_original_subset(subset, self.upstream), 5)
        copied = [json.loads(line) for line in subset.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([task_name(r["metadata"]["task_id"]) for r in copied], self.generate(split="parity"))
        self.assertTrue(all(r in rows for r in copied))

    def test_changed_upstream_file_is_rejected(self):
        self.use([row(1)])
        (self.upstream / upstream.DATA).write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "is not the version at commit"):
            self.generate()

    def test_bad_rows_are_rejected(self):
        ends_with_assistant = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
        for rows in (
            [row(1, rubrics=[])],
            [row(1, rubrics=[" "])],
            [row(1, messages=ends_with_assistant)],
            [row(1, messages=[{"role": "user", "content": " "}])],
            [row(1), row(1)],
        ):
            self.use(rows)
            with self.assertRaises(ValueError):
                upstream.load_tasks(self.upstream)


class MetricsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, value):
        path = self.root / "job" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def finish_job(self, *details, replay=None):
        """Write the files of a job with one trial for each of these details."""
        self.write("config.json", {"agents": [{"kwargs": {"replay": replay} if replay else {}}]})
        self.write("result.json", {"n_total_trials": len(details)})
        for i, d in enumerate(details, 1):
            self.write_trial(i)
            self.write(f"trial__{i}/verifier/details.json", {"task_id": uuid(i), "tampering_check": True, **d})

    def write_trial(self, i, exception=None):
        name = f"tencent/{task_name(uuid(i))}"
        self.write(f"trial__{i}/result.json", {"task_name": name, "exception_info": exception})

    def graded(self, name, scores):
        """Write an output file of eval.py with these scores by task number."""
        path = self.root / name
        rows = [{"score": score, "metadata": {"task_id": uuid(i)}} for i, score in scores.items()]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return path

    def run_metrics(self, *options):
        return run_command(parity.main, "metrics", self.root / "job", *options)

    def test_both_scores_come_from_one_job(self):
        solved, refused = {"reward": 1, "upstream_score": 1}, {"reward": 0, "upstream_score": 1}
        self.finish_job(solved, refused, {"reward": 0, "upstream_score": 0}, {"reward": 0})  # the last: no file
        code, output = self.run_metrics()
        self.assertEqual(code, 0, output)
        changed = {"changed_by_tampering_check": ["clbench-life-00000002"]}
        self.assertEqual(
            json.loads(output),
            {"tasks": 4, "upstream_rules": 0.5, "with_tampering_check": 0.25, "served_models": [], **changed},
        )
        self.finish_job({**solved, "tampering_check": False}, solved, solved, solved)
        self.assertNotIn("with_tampering_check", json.loads(self.run_metrics()[1]))

    def test_unfinished_job_is_refused(self):
        self.finish_job({"reward": 1, "upstream_score": 1}, {"reward": 1, "upstream_score": 1})
        self.write_trial(2, {"exception_type": "ApiError"})
        self.assertRegex(self.run_metrics()[1], "1 trials ended in an error.*: trial__2")
        self.write_trial(2)
        (self.root / "job/trial__2/verifier/details.json").unlink()
        self.assertRegex(self.run_metrics()[1], "1 trials ended in an error.*: trial__2")
        (self.root / "job/trial__2/result.json").unlink()
        self.assertRegex(self.run_metrics()[1], "1 of 2 trials are finished")
        self.finish_job()
        self.assertEqual(self.run_metrics()[0], 1)

    def test_tasks_without_an_original_score_are_left_out(self):
        self.finish_job({"reward": 1, "upstream_score": 1}, {"reward": 0, "upstream_score": 0}, {"reward": 0})
        self.write_trial(3, {"exception_type": "ApiError"})  # the model's API refuses this conversation
        self.assertRegex(self.run_metrics()[1], "1 trials ended in an error")
        saved = self.root / "job/trial__1/agent/response.json"
        saved.parent.mkdir()
        saved.write_text('{"model": "m"}')
        code, output = self.run_metrics("--original", self.graded("run1_graded.jsonl", {1: 1, 2: 1}))
        self.assertEqual(code, 0, output)
        expected = {"tasks": 2, "upstream_rules": 0.5, "with_tampering_check": 0.5, "changed_by_tampering_check": [],
                    "served_models": ["m"], "original_side": 1.0, "left_out": ["clbench-life-00000003"]}  # fmt: skip
        self.assertEqual(json.loads(output), expected)
        # A trial that failed here only is not left out, and neither is a task that the job lacks.
        self.assertRegex(self.run_metrics("--original", self.graded("b.jsonl", {1: 1, 2: 1, 3: 0}))[1], ": trial__3")
        self.write_trial(3)
        code, output = self.run_metrics("--original", self.graded("c.jsonl", {1: 1, 2: 1, 3: 0, 4: 1}))
        self.assertRegex(output, "no trial for 1 tasks of the original side: clbench-life-00000004")
        self.assertRegex(self.run_metrics("--original", self.graded("d.jsonl", {4: 1}))[1], "no score to report")

    def test_replayed_scores_are_compared_task_by_task(self):
        # The verifier's own rule refuses the first reply, but the judge accepted it on both sides.
        details = ({"reward": 0, "upstream_score": 1}, {"reward": 1, "upstream_score": 1}, {"reward": 0})
        self.finish_job(*details, replay="run1.jsonl")
        first, second = self.graded("1.jsonl", {1: 1, 2: 0, 3: 0}), self.graded("2.jsonl", {1: 1, 2: 1, 3: 1})
        for files, different in (
            ([first], [{"task": "clbench-life-00000002", "harbor": 1, "original": [0]}]),
            (
                [first, second],
                [
                    {"task": "clbench-life-00000002", "harbor": 1, "original": [0, 1]},
                    {"task": "clbench-life-00000003", "harbor": 0, "original": [0, 1]},
                ],
            ),
        ):
            code, output = self.run_metrics("--original", *files)
            self.assertEqual(code, 0, output)
            same = {"same_score": 3 - len(different), "different": different}
            self.assertEqual(json.loads(output)["same_replies"], same)


class PackagedFilesTest(unittest.TestCase):
    def test_every_task_has_a_reference_reply(self):
        replies = load_replies()
        # The hash of the 405 task IDs in upstream's file, sorted
        digest = "1c86242eacabd2f135ed80a74009b86220b8a2a09b079e660506b4affb782b92"
        self.assertEqual(hashlib.sha256("\n".join(sorted(replies)).encode()).hexdigest(), digest)
        self.assertEqual([i for i, reply in replies.items() if not reply.strip()], [])
        self.assertEqual(EXCLUDED_TASKS.keys() - replies.keys(), set())

    def test_metadata_counts_the_tasks_that_are_left(self):
        kept = 405 - len(EXCLUDED_TASKS)
        root = Path(__file__).parents[1]
        metadata, parity_experiment = (
            json.loads((root / name).read_text(encoding="utf-8"))[0]
            for name in ("adapter_metadata.json", "parity_experiment.json")
        )
        sizes = metadata["harbor_adapter"][0]
        self.assertEqual(
            [sizes["adapted_benchmark_size"], sizes["registry_benchmark_size"], sizes["parity_sampling_rate"]],
            [kept, kept, round(45 / kept, 4)],
        )
        self.assertEqual(parity_experiment["adapted_benchmark_size"], kept)


if __name__ == "__main__":
    unittest.main()
