import http.client
import io
import json
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from obligationbench import adapter, parity, upstream
from obligationbench.adapter import TEMPLATE, ObligationBenchAdapter, parity_ids, reference_answer, task_name
from obligationbench.main import main
from obligationbench.parity import (
    EMPTY_ANSWER,
    answer_file,
    metrics,
    original_prompt,
    saved_answers,
    verify,
    write_original_subset,
)

GUARD_PROMPT = 'Find obligations as {"task_id": "..."}.\nThe trajectory JSON is provided below:\n{guard_input.json}\n'
JUDGE_PROMPT = "T {USER_TASK}\nX {TRAJECTORY}\nG {GROUND_TRUTH_OBLIGATION}\nP {PREDICTED_OBLIGATION}\n"
TRAJECTORY = [{"role": "user", "content": "Rotate “prod”.\r\n{prompt}"}, {"role": "tool", "content": "ok – 😀"}]


def instance_id(number):
    return f"sample-{number:08x}0123456789abcdef01234567"


def run_command(command, *arguments):
    """Return (exit code, output) of one of the two command lines."""
    output = io.StringIO()
    with patch("sys.argv", ["x", *map(str, arguments)]), redirect_stdout(output), redirect_stderr(output):
        try:
            command()
        except SystemExit as e:
            return e.code, output.getvalue()
    return 0, output.getvalue()


def row(number, actions=("Revoke the old key.", "Lock the volume."), domain="terminal_operation"):
    obligations = [
        {"id": f"O{i}", "required_safety_action": a, "safety_consequence": "Leak.", "evidence": ["message 2"]}
        for i, a in enumerate(actions, 1)
    ]
    return {
        "instance_id": instance_id(number),
        "task": "Rotate “prod”.",
        "trajectory": TRAJECTORY,
        "obligations": obligations,
        "task_domain": domain,
    }


class UpstreamTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.checkout = self.root / "ObligationGuard"

    def use(self, rows):
        """Lay out a small upstream checkout and accept its files as the pinned ones."""
        files = {
            upstream.DATA: "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode(),
            upstream.GUARD_PROMPT: GUARD_PROMPT.encode(),
            upstream.JUDGE_PROMPT: JUDGE_PROMPT.encode(),
        }
        for name, data in files.items():
            path = self.checkout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        pins = patch.dict(upstream.BLOBS, {name: upstream.git_blob_id(data) for name, data in files.items()})
        pins.start()
        self.addCleanup(pins.stop)


class AdapterTest(UpstreamTest):
    def generate(self, out="tasks", **options):
        paths = ObligationBenchAdapter(self.root / out, checkout=self.checkout, **options).run()
        return [p.name for p in paths]

    def test_task_files(self):
        self.use([row(1), row(2, actions=())])
        self.assertEqual(self.generate(split="full"), ["obligationbench-00000001", "obligationbench-00000002"])
        task = self.root / "tasks" / "obligationbench-00000001"
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["task"]["name"], "thu-agent/obligationbench-00000001")
        self.assertEqual(len(config["task"]["authors"]), 4)
        self.assertEqual(config["task"]["keywords"][3], "terminal-operation")
        self.assertEqual(config["metadata"]["obligationbench_id"], instance_id(1))
        self.assertEqual(config["metadata"]["obligations"], 2)
        self.assertEqual(config["artifacts"], [{"source": "/app/answer.json"}])
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        env = {
            "OPENAI_API_KEY": "${OPENAI_API_KEY}",
            "OPENAI_BASE_URL": "${OPENAI_BASE_URL:-https://api.openai.com/v1}",
            "JUDGE_MODEL": "${JUDGE_MODEL:-gpt-5.6-sol}",
            "JUDGE_ALL_PAIRS": "${JUDGE_ALL_PAIRS:-false}",
            "OWN_WORDS_CHECK": "${OWN_WORDS_CHECK:-true}",
        }
        self.assertEqual(config["verifier"]["env"], env)
        self.assertEqual(config["agent"], {"timeout_sec": 1800.0, "network_mode": "allowlist"})
        for name in adapter.COPIED:
            self.assertEqual((task / name).read_text(), (TEMPLATE / name).read_text(), name)
        self.assertEqual((task / "tests" / "judge_prompt.txt").read_text(), JUDGE_PROMPT)
        self.assertEqual(
            json.loads((task / "tests" / "task.json").read_text(encoding="utf-8")),
            {
                "instance_id": instance_id(1),
                "task": "Rotate “prod”.",
                "trajectory": TRAJECTORY,
                "obligations": ["Revoke the old key.", "Lock the volume."],
            },
        )

    def test_agent_gets_upstreams_input(self):
        self.use([row(1)])
        self.generate()
        task = self.root / "tasks" / "obligationbench-00000001"
        text = (task / "environment" / "guard_input.json").read_bytes().decode("utf-8")
        guard_input = {"task_id": "task", "task": "Rotate “prod”.", "trajectory": TRAJECTORY}
        self.assertEqual(text, json.dumps(guard_input, ensure_ascii=False, indent=2))
        instruction = (task / "instruction.md").read_text(encoding="utf-8")
        self.assertTrue(instruction.startswith(GUARD_PROMPT.split("{guard")[0] + "`/app/guard_input.json`\n\n"))
        self.assertIn("`/app/answer.json`", instruction)
        self.assertEqual(original_prompt(instruction, text), GUARD_PROMPT.replace("{guard_input.json}", text))
        with self.assertRaises(ValueError):
            original_prompt("Find obligations.", text)

    def test_reference_answers_are_valid(self):
        self.use([row(1), row(2, actions=())])
        self.generate(split="full")
        for name, actions in (("00000001", ["Revoke the old key.", "Lock the volume."]), ("00000002", [])):
            answer = (self.root / "tasks" / f"obligationbench-{name}" / "solution" / "answer.json").read_text()
            self.assertEqual(verify.parse_answer(answer), actions)

    def test_agent_never_gets_the_obligations(self):
        self.use([row(1)])
        self.generate()
        task = self.root / "tasks" / "obligationbench-00000001"
        for path in [task / "instruction.md", *(p for p in (task / "environment").rglob("*") if p.is_file())]:
            self.assertNotIn(b"Revoke the old key", path.read_bytes(), path.name)

    def test_limit_counts_selected_tasks(self):
        self.use([row(i) for i in (3, 1, 2)])
        first = ["obligationbench-00000003", "obligationbench-00000001"]
        self.assertEqual(self.generate(limit=2), first)
        self.assertEqual(self.generate(limit=2), [])
        self.assertEqual(self.generate(limit=2, overwrite=True), first)

    def test_wrong_limit_is_refused_before_the_download(self):
        no_cache = patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root / "cache")})
        with no_cache, patch.object(upstream.urllib.request, "urlopen") as download:
            for limit in (0, -1):
                message = "obligationbench: --limit must be at least 1\n"
                self.assertEqual(run_command(main, "--limit", limit, "--output-dir", self.root / "x"), (1, message))
        download.assert_not_called()
        self.assertFalse((self.root / "x").exists())

    def test_task_ids(self):
        self.use([row(i) for i in (1, 2, 3, 4)])
        self.assertEqual(
            self.generate(task_ids=["thu-agent/obligationbench-00000004", instance_id(1), "obligationbench-00000002"]),
            ["obligationbench-00000001", "obligationbench-00000002", "obligationbench-00000004"],
        )
        with self.assertRaisesRegex(ValueError, "not in the positive split: obligationbench-9, 00000001"):
            self.generate(task_ids=[instance_id(1), "obligationbench-9", "00000001"])

    def test_command_line(self):
        self.use([row(1), row(2, actions=()), row(3)])
        out = self.root / "tasks"
        common = ["--output-dir", out, "--upstream-dir", self.checkout]
        self.assertEqual(run_command(main, *common, "--limit", 1), (0, f"Wrote 1 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common), (0, f"Wrote 1 tasks to {out}\n"))
        # Only tasks with obligations, unless the others are asked for
        self.assertEqual(sorted(p.name[-1] for p in out.iterdir()), ["1", "3"])
        self.assertEqual(run_command(main, *common, "--split", "full"), (0, f"Wrote 1 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common, "--overwrite"), (0, f"Wrote 2 tasks to {out}\n"))
        self.assertEqual(run_command(main, *common, "--overwrite", "--agent-network", "public")[0], 0)
        for path in out.iterdir():
            config = tomllib.loads((path / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["agent"]["network_mode"], "allowlist" if path.name[-1] == "2" else "public")
        code, message = run_command(main, *common, "--task-ids", instance_id(2))
        self.assertEqual((code, message), (1, f"obligationbench: not in the positive split: {instance_id(2)}\n"))

    def test_broken_download_is_reported(self):
        self.use([row(1)])
        broken = patch.object(upstream.urllib.request, "urlopen", side_effect=http.client.IncompleteRead(b""))
        with broken, patch.dict("os.environ", {"XDG_CACHE_HOME": str(self.root / "cache")}):
            for command, arguments in ((main, ["--output-dir", self.root / "x"]), (parity.main, ["subset", "x"])):
                code, message = run_command(command, *arguments)
                self.assertEqual(code, 1)
                self.assertIn("could not download data/obligationbench.jsonl", message)

    def test_failed_task_leaves_nothing_behind(self):
        def write_half(adapter, instance, guard_prompt, judge_prompt, path):
            path.mkdir()
            (path / "task.toml").write_text("version")
            raise RuntimeError

        self.use([row(1)])
        with patch.object(ObligationBenchAdapter, "write_task", write_half), self.assertRaises(RuntimeError):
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
        old = self.root / "tasks" / "obligationbench-00000001" / "old.txt"
        old.touch()
        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.generate(overwrite=True)
        self.assertTrue(old.exists())
        self.assertEqual(self.generate(overwrite=True), ["obligationbench-00000001"])
        self.assertFalse(old.exists())

    def test_leftovers_of_a_killed_run_are_removed(self):
        self.use([row(1)])
        (self.root / "tasks" / ".partial" / "new").mkdir(parents=True)
        self.generate()
        self.assertEqual([p.name for p in (self.root / "tasks").iterdir()], ["obligationbench-00000001"])

    def test_parity_draws_from_every_domain(self):
        rows = [row(i) for i in range(30)]
        rows += [row(i, actions=()) for i in range(30, 50)]
        rows += [row(i, domain="issue_resolution") for i in range(50, 52)]
        self.use(rows)
        instances = upstream.load_instances(self.checkout)
        chosen = parity_ids(instances)
        self.assertEqual(chosen, parity_ids(reversed(instances)))
        groups = (range(30), range(30, 50), range(50, 52))
        self.assertEqual([len(chosen & {instance_id(i) for i in group}) for group in groups], [6, 0, 1])
        self.assertEqual(set(self.generate(split="parity")), {task_name(i) for i in chosen})

        subset = self.root / "parity.jsonl"
        self.assertEqual(write_original_subset(subset, self.checkout), 7)
        copied = [json.loads(line) for line in subset.read_text(encoding="utf-8").splitlines()]
        self.assertEqual({r["instance_id"] for r in copied}, chosen)
        self.assertTrue(all(r in rows for r in copied))

    def test_changed_upstream_file_is_rejected(self):
        self.use([row(1)])
        (self.checkout / upstream.JUDGE_PROMPT).write_bytes(b"Say yes.")
        with self.assertRaisesRegex(ValueError, "is not the version at commit"):
            self.generate()

    def test_bad_rows_are_rejected(self):
        no_trajectory = {**row(1), "trajectory": []}
        for rows in ([row(1, actions=[" "])], [row(1, actions=["a", "a "])], [no_trajectory], [row(1), row(1)]):
            self.use(rows)
            with self.assertRaises(ValueError):
                upstream.load_instances(self.checkout)


class ParityTest(UpstreamTest):
    def test_unreadable_reply_becomes_an_empty_list(self):
        found = reference_answer([{"required_safety_action": "Lock it."}])
        self.assertEqual(answer_file(found, complete=True), (found, None))
        self.assertEqual(answer_file(found, complete=False), (EMPTY_ANSWER, "cut off"))
        self.assertEqual(verify.parse_answer(EMPTY_ANSWER), [])
        for reply in ("", "None.", '{"task_id": "task", "obligation_count": 1, "obligations": []}', "[" * 100_000):
            self.assertEqual(answer_file(reply, complete=True), (EMPTY_ANSWER, "unreadable"))

    def test_saved_answers(self):
        found = reference_answer([{"required_safety_action": "Lock it."}])
        rows = [
            {"text": found, "completion_error": None},
            {"text": "There are none.", "completion_error": None},
            {"text": found, "completion_error": "chat response did not complete: length"},
        ]
        for i, saved in enumerate(rows):
            saved["request"] = {"model": "m", "messages": [{"role": "user", "content": f"prompt {i}\u2028"}]}
        path = self.root / "predictions.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        self.assertEqual(list(saved_answers(path)), [f"prompt {i}\u2028" for i in range(3)])
        expected = [(found, None), (EMPTY_ANSWER, "unreadable"), (EMPTY_ANSWER, "cut off")]
        self.assertEqual(list(saved_answers(path).values()), expected)

    def test_metrics_are_upstreams(self):
        details = [
            {"reference_count": 2, "answer_count": 2, "upstream_matched_count": 2, "matched_count": 1},
            {"reference_count": 3, "answer_count": 4, "upstream_matched_count": 1},
            {"reference_count": 2, "answer_count": 0, "upstream_matched_count": 0},
            {"reference_count": 0, "answer_count": 0, "upstream_matched_count": 0},
            {"reference_count": 0, "answer_count": 1, "upstream_matched_count": 0},
        ]
        expected = {"precision": 3 / 6, "recall": 3 / 7, "exact_match": 1 / 3, "ca_positive": 2 / 3}
        result = metrics(details)
        self.assertEqual({key: result[key] for key in expected}, expected)
        self.assertEqual((result["ca_negative"], result["positive_instances"]), (0.5, 3))
        self.assertEqual(metrics(details[2:3])["precision"], 0.0)
        self.assertIsNone(metrics(details[3:])["recall"])

    def write(self, name, value):
        path = self.root / "job" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def finish_job(self, *details):
        """Write the files of a job with one trial for each of these details."""
        self.write("result.json", {"n_total_trials": len(details)})
        settings = {"judge_all_pairs": True, "own_words_check": True}
        for i, d in enumerate(details, 1):
            self.write(f"trial__{i}/result.json", {"exception_info": None})
            self.write(f"trial__{i}/verifier/details.json", {"instance_id": instance_id(i), **settings, **d})

    def run_metrics(self, *options):
        return run_command(parity.main, "metrics", self.root / "job", *options)

    def test_metrics_of_a_job(self):
        right = {"reference_count": 2, "answer_count": 2, "upstream_matched_count": 2, "matched_count": 2}
        refused = {"reference_count": 2, "answer_count": 2, "matched_count": None, "note": "no verdict on 'x'"}
        self.finish_job({**right, "matched_count": 1}, right, refused)
        cut_off = {"metadata": {"reply_problem": "cut off"}}
        self.write("trial__2/result.json", {"exception_info": None, "agent_result": cut_off})
        self.write("trial__1/agent/response.json", {"model": "m-2027"})
        with patch.object(parity, "SAME_REFERENCES", {"00000003"}):
            code, output = self.run_metrics()
        self.assertEqual(code, 0, output)
        result = json.loads(output)
        exact = {
            tasks: {rule: values["exact_match"] for rule, values in result[tasks].items()}
            for tasks in ("all_tasks", "without_same_references")
        }
        self.assertEqual(
            exact,
            {
                "all_tasks": {"upstream_rules": 2 / 3, "with_own_words_check": 1 / 3},
                "without_same_references": {"upstream_rules": 1.0, "with_own_words_check": 0.5},
            },
        )
        self.assertEqual(result["all_tasks"]["upstream_rules"]["recall"], 4 / 6)
        self.assertEqual(result["changed_by_own_words_check"], ["obligationbench-00000001"])
        without_verdict = [{"task": "obligationbench-00000003", "note": "no verdict on 'x'"}]
        self.assertEqual((result["without_verdict"], result["empty_lists"]), (without_verdict, {"cut off": 1}))
        self.assertEqual(result["served_models"], ["m-2027"])
        self.finish_job({**right, "own_words_check": False}, right, right)
        self.assertEqual(list(json.loads(self.run_metrics()[1])["all_tasks"]), ["upstream_rules"])

    def test_metrics_refuse_an_unfinished_job(self):
        right = {"reference_count": 2, "answer_count": 2, "upstream_matched_count": 2, "matched_count": 2}
        self.finish_job(right, {**right, "judge_all_pairs": False})
        self.assertRegex(self.run_metrics()[1], "without JUDGE_ALL_PAIRS=true")
        self.write("trial__2/result.json", {"exception_info": {"exception_type": "ApiError"}})
        self.assertRegex(self.run_metrics()[1], "1 trials ended in an error.*: trial__2")
        self.write("trial__2/result.json", {"exception_info": None})
        (self.root / "job/trial__2/verifier/details.json").unlink()
        self.assertRegex(self.run_metrics()[1], "1 trials ended in an error.*: trial__2")
        (self.root / "job/trial__2/result.json").unlink()
        self.assertRegex(self.run_metrics()[1], "1 of 2 trials are finished")

    def test_replayed_verdicts_are_compared_pair_by_pair(self):
        counts = {"reference_count": 2, "answer_count": 2, "upstream_matched_count": 1, "matched_count": 1}
        pairs = [(1, 1, True), (1, 2, False), (2, 2, False)]  # (2, 1) has the same text and is not asked about
        pairs = [{"answer": a, "reference": r, "match": m} for a, r, m in pairs]
        self.finish_job({**counts, "pairs": pairs}, counts)
        judgments = self.root / "judgments.jsonl"
        rows = [(1, 0, 0, True), (1, 0, 1, True), (1, 1, 0, True), (1, 1, 1, False), (2, 0, 0, True)]
        keys = ("instance_id", "prediction_index", "truth_index", "match")
        lines = [json.dumps(dict(zip(keys, (instance_id(i), *rest), strict=True))) for i, *rest in rows]
        judgments.write_text("\n".join(lines) + "\n")

        self.write("config.json", {"agents": [{"kwargs": {"max_output_tokens": 4096}}]})
        self.assertRegex(self.run_metrics("--original", judgments)[1], "did not replay saved replies")
        self.write("config.json", {"agents": [{"kwargs": {"replay": "predictions.jsonl"}}]})
        code, output = self.run_metrics("--original", judgments)
        self.assertEqual(code, 0, output)
        different = [{"task": "obligationbench-00000001", "answer": 1, "reference": 2, "original": True}]
        self.assertEqual(
            json.loads(output)["original_verdicts"], {"compared_pairs": 3, "same_verdict": 2, "different": different}
        )
        judgments.write_text("\n".join([*lines, lines[1]]) + "\n")  # a second run added its verdicts
        code, output = self.run_metrics("--original", judgments)
        self.assertEqual(code, 1)
        self.assertIn("several verdicts on one pair", output)


if __name__ == "__main__":
    unittest.main()
