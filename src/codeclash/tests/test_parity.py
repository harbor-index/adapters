"""Synthetic unit fixtures only; none are model runs or parity evidence."""

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path

import math
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/summarize_parity.py"
SPEC = importlib.util.spec_from_file_location("summarize_parity", SCRIPT)
parity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(parity)


def metadata(winners=("sonnet", "Tie")):
    players = [
        {
            "name": name,
            "agent": "mini",
            "config": {
                "model": {
                    "model_class": parity.PROVIDER_CLASS,
                    "model_name": f"claude-{name}-5-5",
                }
            },
        }
        for name in ("sonnet", "haiku")
    ]
    return {
        "config": {
            "players": players,
            "tournament": {"rounds": 2},
            "game": {"name": "BattleSnake"},
        },
        "agents": [
            {
                "name": p["name"],
                "agent_stats": {str(r): {"api_calls": 2} for r in (1, 2)},
            }
            for p in players
        ],
        "round_stats": {
            str(r): {
                "round_num": r,
                "winner": winner,
                "scores": {p["name"]: float(r) for p in players},
                "player_stats": {
                    p["name"]: {"valid_submit": True, "score": float(r)}
                    for p in players
                },
            }
            for r, winner in enumerate(("haiku", *winners))
        },
    }


def save(root, name, value):
    path = root / f"synthetic-{name}.json"
    path.write_text(json.dumps(value))
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def complete_manifest(root, winners_by_run=None):
    runs = []
    winners_by_run = winners_by_run or {}
    image = {
        "image_id": "sha256:synthetic-test-image",
        "source_commit": "synthetic-source",
    }
    for harness in ("original", "harbor"):
        for repeat in (1, 2, 3):
            run_id = f"{harness}-{repeat}"
            winners = winners_by_run.get((harness, repeat), ("sonnet", "Tie"))
            meta = metadata(winners)
            meta["tournament_id"] = run_id
            # The first player has an explicit label. Native PvP fills the second.
            meta["config"]["players"][0]["commit_label"] = "ref-"
            effective_config = deepcopy(meta["config"])
            meta["config"]["players"][1]["commit_label"] = ""
            records = []
            for name in ("sonnet", "haiku"):
                for call in range(4):
                    number = len(runs) * 8 + len(records) + 1
                    records.append(
                        {
                            "run_id": run_id,
                            "number": number,
                            "response_id": f"synthetic-response-{number}",
                            "model": f"claude-{name}-5-5",
                            "status": "completed",
                            "actual_nanodollars": 100,
                            "usage": {
                                "input_tokens": 10,
                                "output_tokens": 10,
                                "cache_creation_input_tokens": 0,
                                "cache_read_input_tokens": 0,
                            },
                        }
                    )
            ledger = {"plan_sha256": "test-plan", "requests": records}
            provenance = {
                "run_id": run_id,
                "arena": "battlesnake",
                "image_id": image["image_id"],
                "upstream_commit": "test-pin",
                "source_commit": image["source_commit"],
                "effective_config_sha256": parity.canonical(effective_config),
                "image_labels": {
                    "org.codeclash.workspace-revision": image["source_commit"]
                },
            }
            evidence = {
                "native_config": save(root, run_id + "-config", effective_config),
                "metadata": save(root, run_id + "-metadata", meta),
                "provenance": save(root, run_id + "-provenance", provenance),
                "provider_ledger": save(root, run_id + "-ledger", ledger),
            }
            if harness == "harbor":
                evidence["verification"] = save(
                    root,
                    run_id + "-verification",
                    {
                        "status": "verified",
                        "diagnostic_only": False,
                        "arena": "battlesnake",
                        "player_names": ["sonnet", "haiku"],
                        "edit_rounds": 2,
                        "baseline_in_metric": False,
                        "rounds": [
                            {"round": n, "winner": r["winner"], "scores": r["scores"]}
                            for n, r in enumerate(meta["round_stats"].values())
                        ],
                        "rewards": {
                            "sonnet_mean_tertiary": sum(
                                {"sonnet": 1, "Tie": 0.5, "haiku": 0}[w]
                                for w in winners
                            )
                            / len(winners)
                        },
                    },
                )
            execution = {
                "run_id": run_id,
                "native_run_id": run_id,
                "harness": harness,
                "arena": "battlesnake",
                "returncode": 0,
                "timed_out": False,
                "all_owned_containers_absent": True,
                "upstream_commit": "test-pin",
                "plan_sha256": "test-plan",
                "source_sha256": {"test": "digest"},
                "image_id": image["image_id"],
                "metadata_tournament_id": run_id,
                "provider_request_numbers": [r["number"] for r in records],
                "evidence_sha256": {
                    k: v["sha256"]
                    for k, v in evidence.items()
                    if k != "provider_ledger"
                },
            }
            evidence["execution"] = save(root, run_id + "-execution", execution)
            runs.append(
                {
                    "run_id": run_id,
                    "phase": "cohort",
                    "arena": "battlesnake",
                    "harness": harness,
                    "repeat": repeat,
                    "status": "completed",
                    "evidence": evidence,
                }
            )
    return {
        "schema_version": 1,
        "arenas": ["battlesnake"],
        "repeats_per_harness": 3,
        "metric_player": "sonnet",
        "upstream_commit": "test-pin",
        "source_sha256": {"test": "digest"},
        "images": {"battlesnake": image},
        "runs": runs,
    }


def replace_evidence(root, run, key, value):
    run["evidence"][key] = save(root, run["run_id"] + "-changed-" + key, value)
    if key not in ("execution", "provider_ledger"):
        execution = json.loads(
            (root / run["evidence"]["execution"]["path"]).read_text()
        )
        execution["evidence_sha256"][key] = run["evidence"][key]["sha256"]
        run["evidence"]["execution"] = save(
            root, run["run_id"] + "-rebound-execution", execution
        )


class ParityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def test_fixed_player_and_baseline_excluded(self):
        meta = metadata()
        self.assertEqual(parity.native_score(meta, "sonnet", 2)["score"], 0.75)
        self.assertEqual(parity.native_score(meta, "haiku", 2)["score"], 0.25)

    def test_invalid_tie_is_preserved_not_oracle_success(self):
        meta = metadata(("Tie", "Tie"))
        for row in meta["round_stats"].values():
            for info in row["player_stats"].values():
                info["valid_submit"] = False
        result = parity.native_score(meta, "sonnet", 2)
        self.assertEqual(result["score"], 0.5)
        self.assertEqual(len(result["invalid_submissions"]), 6)

    def test_sample_sem(self):
        result = parity.moments([0, 0.5, 1])
        self.assertEqual(result["mean"], 0.5)
        self.assertTrue(math.isclose(result["sample_sem"], 0.2886751345948129))

    def test_native_metadata_rejected(self):
        for mutation in (
            "missing_round",
            "unknown_winner",
            "nan_score",
            "invalid_validity",
        ):
            with self.subTest(mutation=mutation):
                meta = metadata()
                if mutation == "missing_round":
                    del meta["round_stats"]["1"]
                elif mutation == "unknown_winner":
                    meta["round_stats"]["1"]["winner"] = "Other"
                elif mutation == "nan_score":
                    meta["round_stats"]["1"]["player_stats"]["sonnet"]["score"] = float(
                        "nan"
                    )
                else:
                    meta["round_stats"]["1"]["player_stats"]["sonnet"][
                        "valid_submit"
                    ] = 1
                with self.assertRaises(ValueError):
                    parity.native_score(meta, "sonnet", 2)

    def test_complete_fixture_aggregation(self):
        result = parity.summarize(complete_manifest(self.root), self.root)
        self.assertEqual(result["status"], "complete_real_model_observations")
        self.assertEqual(result["groups"]["battlesnake"]["original"]["n"], 3)
        self.assertIs(result["groups"]["battlesnake"]["sem_ranges_overlap"], True)
        self.assertIs(result["parity_claim"], False)

    def test_observed_ranges_and_paired_mse_ignore_manifest_order(self):
        winners = {
            ("original", 1): ("haiku", "haiku"),
            ("original", 2): ("haiku", "haiku"),
            ("original", 3): ("haiku", "Tie"),
            ("harbor", 1): ("haiku", "Tie"),
            ("harbor", 2): ("sonnet", "sonnet"),
            ("harbor", 3): ("sonnet", "sonnet"),
        }
        manifest = complete_manifest(self.root, winners)
        runs = manifest["runs"]
        runs[3:] = reversed(runs[3:])
        group = parity.summarize(manifest, self.root)["groups"]["battlesnake"]
        self.assertEqual(group["original"]["observed_range"], [0, 0.25])
        self.assertEqual(group["harbor"]["observed_range"], [0.25, 1])
        self.assertTrue(group["observed_ranges_overlap"])
        self.assertFalse(group["sem_ranges_overlap"])
        self.assertAlmostEqual(group["paired_repeat_mse"], 13 / 24)

        winners[("original", 3)] = ("haiku", "haiku")
        separate = complete_manifest(self.root, winners)
        group = parity.summarize(separate, self.root)["groups"]["battlesnake"]
        self.assertFalse(group["observed_ranges_overlap"])

    def test_failed_attempt_not_silently_dropped(self):
        manifest = complete_manifest(self.root)
        manifest["runs"][0].update(status="failed", failure="synthetic timeout")
        result = parity.summarize(manifest, self.root)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["groups"], {})
        self.assertEqual(len(result["runs"]), 6)
        self.assertEqual(result["runs"][0]["failure"], "synthetic timeout")

    def test_bad_cohort_rejected(self):
        for mutation in (
            "duplicate_slot",
            "missing_slot",
            "boolean_repeat",
            "duplicate_evidence",
            "tampered_file",
            "synthetic_marker",
            "diagnostic_provider",
        ):
            with self.subTest(mutation=mutation):
                manifest = complete_manifest(self.root)
                first, second = manifest["runs"][:2]
                if mutation == "duplicate_slot":
                    second["repeat"] = first["repeat"]
                elif mutation == "missing_slot":
                    manifest["runs"].pop()
                elif mutation == "boolean_repeat":
                    first["repeat"] = True
                elif mutation == "duplicate_evidence":
                    second["evidence"]["metadata"] = deepcopy(
                        first["evidence"]["metadata"]
                    )
                elif mutation == "tampered_file":
                    (self.root / first["evidence"]["metadata"]["path"]).write_text("{}")
                elif mutation == "synthetic_marker":
                    manifest["synthetic_test_fixture"] = True
                else:
                    ref = first["evidence"]["native_config"]
                    config = json.loads((self.root / ref["path"]).read_text())
                    config["players"][0]["config"]["model"]["model_class"] = (
                        "deterministic"
                    )
                    meta = json.loads(
                        (self.root / first["evidence"]["metadata"]["path"]).read_text()
                    )
                    meta["config"] = config
                    first["evidence"]["native_config"] = save(
                        self.root, "changed-config", config
                    )
                    first["evidence"]["metadata"] = save(
                        self.root, "changed-meta", meta
                    )
                with self.assertRaises(ValueError):
                    parity.summarize(manifest, self.root)

    def test_harbor_metric_disagreement_rejected(self):
        manifest = complete_manifest(self.root)
        last = manifest["runs"][-1]
        verification = json.loads(
            (self.root / last["evidence"]["verification"]["path"]).read_text()
        )
        verification["rewards"]["sonnet_mean_tertiary"] = 0.25
        replace_evidence(self.root, last, "verification", verification)
        with self.assertRaisesRegex(ValueError, "metric disagreement"):
            parity.summarize(manifest, self.root)

    def test_changed_native_commit_label_is_rejected(self):
        manifest = complete_manifest(self.root)
        run = manifest["runs"][0]
        meta = json.loads((self.root / run["evidence"]["metadata"]["path"]).read_text())
        meta["config"]["players"][0]["commit_label"] = ""
        replace_evidence(self.root, run, "metadata", meta)
        with self.assertRaisesRegex(ValueError, "Metadata/config mismatch"):
            parity.summarize(manifest, self.root)

    def test_cross_bindings_and_request_counts(self):
        for mutation in (
            "provider_count",
            "duplicate_response",
            "image_mismatch",
            "arena_mismatch",
            "source_mismatch",
            "usage_nan",
            "verifier_round",
        ):
            with self.subTest(mutation=mutation):
                manifest = complete_manifest(self.root)
                run = manifest["runs"][-1]
                if mutation in ("provider_count", "duplicate_response", "usage_nan"):
                    key = "provider_ledger"
                    value = json.loads(
                        (self.root / run["evidence"][key]["path"]).read_text()
                    )
                    if mutation == "provider_count":
                        value["requests"].pop()
                    elif mutation == "duplicate_response":
                        value["requests"][1]["response_id"] = value["requests"][0][
                            "response_id"
                        ]
                    else:
                        value["requests"][0]["usage"]["input_tokens"] = float("nan")
                elif mutation == "verifier_round":
                    key = "verification"
                    value = json.loads(
                        (self.root / run["evidence"][key]["path"]).read_text()
                    )
                    value["rounds"][1]["winner"] = "haiku"
                else:
                    key = "execution"
                    value = json.loads(
                        (self.root / run["evidence"][key]["path"]).read_text()
                    )
                    field = {
                        "image_mismatch": "image_id",
                        "arena_mismatch": "arena",
                        "source_mismatch": "source_sha256",
                    }[mutation]
                    value[field] = "wrong"
                replace_evidence(self.root, run, key, value)
                with self.assertRaises(ValueError):
                    parity.summarize(manifest, self.root)


if __name__ == "__main__":
    unittest.main()
