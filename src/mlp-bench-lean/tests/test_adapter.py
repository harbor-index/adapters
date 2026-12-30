"""No model, compiler or container needed. Set MLP_BENCH_SOURCE for generator checks."""

import json
import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mlp_bench_lean.adapter import REV, convert, slug, target_order
from mlp_bench_lean.metric import aggregate
from mlp_bench_lean.results import harbor, original, reconcile


def inventory():
    return [
        {
            "id": f"id{i}",
            "task": f"mlp-id{i}",
            "targets": 3 if i < 20 else 1,
            "revision": REV,
            "target_order": target_order(
                [f"id{i}::{j}" for j in range(3 if i < 20 else 1)]
            ),
        }
        for i in range(80)
    ]


class ReleaseTests(unittest.TestCase):
    def test_wrong_download_rejected_before_import(self):
        with (
            TemporaryDirectory() as temp,
            patch(
                "mlp_bench_lean.adapter.urlopen", return_value=BytesIO(b"untrusted")
            ) as fetch,
        ):
            output = Path(temp) / "tasks"
            with self.assertRaisesRegex(ValueError, "Unexpected release"):
                convert(None, output)
            self.assertIn("/" + REV + "/", fetch.call_args.args[0])
            self.assertFalse(list(output.iterdir()))

    def test_missing_local_source_never_uses_network(self):
        with (
            TemporaryDirectory() as temp,
            patch("mlp_bench_lean.adapter.urlopen") as fetch,
        ):
            with self.assertRaises(FileNotFoundError):
                convert(Path(temp) / "missing", Path(temp) / "tasks")
            fetch.assert_not_called()


class ResultsTests(unittest.TestCase):
    def setUp(self):
        self.manifest = inventory()
        self.trials = [
            (m["id"], [i < 20] * m["targets"], m["task"], m["target_order"])
            for i, m in enumerate(self.manifest)
        ]

    def test_all_research_no_graduate(self):
        panel = reconcile(self.manifest, reversed(self.trials))
        self.assertEqual(sum(t.count("1") for t in panel.values()), 60)
        self.assertEqual(sum(map(len, panel.values())), 120)

    def test_dataset_metric(self):
        rows = [{"reward": int(i < 20), "research": int(i < 20)} for i in range(80)]
        self.assertEqual(aggregate(rows), {"target_solve_rate": 0.5})
        rows[0]["reward"] = 2 / 3
        self.assertEqual(aggregate(rows), {"target_solve_rate": 59 / 120})
        self.assertNotIn("target_solve_rate", aggregate(rows + [None]))
        for bad in [0.4, float("nan"), -1, True]:
            with self.assertRaises(ValueError):
                aggregate([{"reward": bad, "research": 1}])

    def test_missing_or_duplicate(self):
        for group in (self.trials[1:], self.trials + [self.trials[0]]):
            with self.assertRaises(ValueError):
                reconcile(self.manifest, group)

    def test_invalid_flags_or_name(self):
        for flags, name in [
            ([True], "mlp-id0"),
            ([0, 0, 0], "mlp-id0"),
            ([True] * 3, "wrong"),
        ]:
            with self.assertRaises(ValueError):
                reconcile(
                    self.manifest,
                    [
                        ("id0", flags, name, self.manifest[0]["target_order"]),
                        *self.trials[1:],
                    ],
                )

    def test_reordered_targets(self):
        self.manifest[0]["target_order"] = target_order(["id0::2", "id0::1", "id0::0"])
        with self.assertRaisesRegex(ValueError, "order mismatch"):
            reconcile(self.manifest, self.trials)

    def test_explicit_no_answer_only(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "scores.jsonl").write_text(
                json.dumps(
                    {
                        "id": "id20",
                        "n_targets": 1,
                        "n_targets_solved": 0,
                        "targets": [{"label": "0", "per_target_solved": False}],
                        "error": "no completed file",
                        "checked": False,
                        "kernel_unsound": False,
                    }
                )
            )
            with self.assertRaises(ValueError):
                list(original(root))
            self.assertEqual(
                list(original(root, {"id20"})),
                [("id20", [False], None, self.manifest[20]["target_order"])],
            )

    def test_smoke(self):
        chosen = self.trials[:2] + self.trials[20:26]
        self.assertEqual(len(reconcile(self.manifest, chosen, True)), 8)
        with self.assertRaises(ValueError):
            reconcile(self.manifest, self.trials, True)

    def test_both_formats_and_mismatched_reward(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for i, (key, flags, task, order) in enumerate(self.trials):
                trial = root / str(i)
                v = trial / "verifier"
                v.mkdir(parents=True)
                score = sum(flags) / len(flags)
                (v / "targets.json").write_text(
                    json.dumps(
                        {
                            "id": key,
                            "flags": flags,
                            "target_order": order,
                            "targets": len(flags),
                            "solved": sum(flags),
                            "status": "compiled",
                            "whole_file_ok": bool(score),
                        }
                    )
                )
                metrics = {"reward": score, "research": int(len(flags) == 3)}
                (v / "reward.json").write_text(json.dumps(metrics))
                (v / "reward.txt").write_text(str(score))
                (trial / "result.json").write_text(
                    json.dumps(
                        {
                            "task_name": task,
                            "reward_valid": True,
                            "verifier_environment_mode": "separate",
                            "verifier_result": {"rewards": metrics},
                        }
                    )
                )
                with (root / "scores.jsonl").open("a") as out:
                    print(
                        json.dumps(
                            {
                                "id": key,
                                "checked": True,
                                "kernel_unsound": False,
                                "targets": [
                                    {"per_target_solved": f, "target_id": f"{key}::{j}"}
                                    for j, f in enumerate(flags)
                                ],
                                "n_targets": len(flags),
                                "n_targets_solved": sum(flags),
                            }
                        ),
                        file=out,
                    )
            self.assertEqual(
                reconcile(self.manifest, original(root)),
                reconcile(self.manifest, harbor(root)),
            )
            (v / "reward.txt").write_text("1")
            with self.assertRaises(ValueError):
                list(harbor(root))


@unittest.skipUnless(os.getenv("MLP_BENCH_SOURCE"), "provide the pinned local source")
class GeneratorTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = Path(os.environ["MLP_BENCH_SOURCE"])
        self.out = self.root / "tasks"

    def test_selector_preserves_requested_order(self):
        ids = ["v23-20-411", "ch1_proposition_1_11"]
        selected = convert(self.source, self.out, [ids[0], slug(ids[1])])
        self.assertEqual([r["id"] for r in selected], ids)
        self.assertEqual([r["targets"] for r in selected], [3, 1])
        self.assertEqual(selected[0]["decls"], 4)

    def test_limits_and_unknown_ids(self):
        for kwargs in (
            {"limit": 0},
            {"ids": ["bogus"]},
            {"ids": ["v23-20-411", "mlp-v23-20-411"]},
        ):
            with self.assertRaises(ValueError):
                convert(self.source, self.out, **kwargs)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_overwrite_preserves_backup(self):
        (row,) = convert(self.source, self.out, limit=1)
        marker = self.out / row["task"] / "user-note"
        marker.write_text("preserve this")
        with self.assertRaises(FileExistsError):
            convert(self.source, self.out, limit=1)
        convert(self.source, self.out, limit=1, overwrite=True)
        (backup,) = self.root.glob(".tasks-previous-*")
        self.assertEqual(
            (backup / row["task"] / marker.name).read_text(), "preserve this"
        )

    def test_disallow_link_destination(self):
        self.out.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            convert(self.source, self.out, limit=1)

    def test_stale_panel_cannot_expand_selection(self):
        previous = convert(self.source, self.out, limit=2)
        with self.assertRaisesRegex(ValueError, "clean output"):
            convert(self.source, self.out, limit=1, overwrite=True)
        self.assertTrue((self.out / previous[1]["task"] / "task.toml").is_file())

    def test_foreign_import_cache(self):
        import sys

        with (
            patch.dict(sys.modules, {"mlpbench": object()}),
            self.assertRaisesRegex(RuntimeError, "fresh interpreter"),
        ):
            convert(self.source, self.out, limit=1)

    def test_refuse_nested_output(self):
        with self.assertRaisesRegex(ValueError, "separate source"):
            convert(self.source, self.source / "new-output", limit=1)

    def test_changed_source_fails_before_import(self):
        bad = self.root / "bad"
        (bad / "src/mlpbench").mkdir(parents=True)
        (bad / "src/mlpbench/__init__.py").write_text("raise AssertionError")
        with self.assertRaisesRegex(ValueError, "Unexpected release"):
            convert(bad, self.out, limit=1)
