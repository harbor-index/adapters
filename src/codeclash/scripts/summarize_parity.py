"""Aggregate matched real-model evidence; never run models or invent missing trials.

The manifest lists every planned cohort slot and hashes its local evidence files.
Canary rows are retained in provenance but excluded from cohort statistics. Native
metadata and provider usage must exist; deterministic smoke reports are rejected.
Mean ± sample SEM overlap is descriptive and does not establish equivalence.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any

PROVIDER_CLASS = "codeclash.agents.mini_anthropic_model.AnthropicModel"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def canonical(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def load_evidence(reference: dict, root: Path) -> dict:
    path = Path(reference["path"])
    if not path.is_absolute():
        path = root / path
    content = path.read_bytes()
    require(
        hashlib.sha256(content).hexdigest() == reference["sha256"],
        f"Evidence digest mismatch: {path}",
    )
    value = json.loads(content)
    require(isinstance(value, dict), f"Evidence must be an object: {path}")
    require(
        not value.get("synthetic_test_fixture"), "Synthetic fixture is not run evidence"
    )
    return value


def native_score(metadata: dict, player: str, rounds: int) -> dict:
    """One tournament observation: fixed player's mean native 0/0.5/1 score."""
    require(type(rounds) is int and rounds > 0, "Invalid edit-round count")
    names = [p["name"] for p in metadata["config"]["players"]]
    require(
        len(names) == 2 and len(set(names)) == 2, "Tertiary metric requires two players"
    )
    require(player in names, "Metric player missing")
    stats = metadata["round_stats"]
    require(
        set(stats) == {str(r) for r in range(rounds + 1)}, "Missing/extra native round"
    )
    values, invalid, raw_scores = [], [], {}
    for number in range(rounds + 1):
        row = stats[str(number)]
        require(row["round_num"] == number, "Round identity mismatch")
        require(row["winner"] in [*names, "Tie"], "Unknown native winner")
        require(set(row["player_stats"]) == set(names), "Incomplete player validity")
        raw_scores[str(number)] = {}
        for name in names:
            info = row["player_stats"][name]
            require(type(info["valid_submit"]) is bool, "Missing native validity flag")
            score = info["score"]
            require(
                type(score) in (int, float) and math.isfinite(score),
                "Invalid native score",
            )
            raw_scores[str(number)][name] = score
            if not info["valid_submit"]:
                invalid.append(
                    {
                        "round": number,
                        "player": name,
                        "reason": info.get("invalid_reason", ""),
                    }
                )
        if number:
            values.append(
                0.5 if row["winner"] == "Tie" else float(row["winner"] == player)
            )
    return {
        "score": statistics.mean(values),
        "round_tertiary": values,
        "invalid_submissions": invalid,
        "raw_scores_including_baseline": raw_scores,
    }


def moments(values: list[float]) -> dict:
    require(len(values) >= 2, "Sample SEM needs at least two independent tournaments")
    mean = statistics.mean(values)
    sem = statistics.stdev(values) / math.sqrt(len(values))
    return {
        "n": len(values),
        "values": values,
        "mean": mean,
        "sample_sem": sem,
        "mean_plus_minus_sem": [mean - sem, mean + sem],
        "observed_range": [min(values), max(values)],
    }


def summarize(manifest: dict, root: Path) -> dict:
    require(manifest.get("schema_version") == 1, "Unsupported manifest schema")
    require(
        not manifest.get("synthetic_test_fixture"),
        "Synthetic fixture is not real parity",
    )
    arenas = manifest["arenas"]
    repeats = manifest["repeats_per_harness"]
    require(
        isinstance(arenas, list) and arenas and len(set(arenas)) == len(arenas),
        "Invalid arenas",
    )
    require(type(repeats) is int and repeats >= 2, "Need at least two repeats")
    player = manifest["metric_player"]
    expected = {
        (a, h, r)
        for a in arenas
        for h in ("original", "harbor")
        for r in range(1, repeats + 1)
    }
    runs = manifest["runs"]
    require(len({r["run_id"] for r in runs}) == len(runs), "Duplicate run ID")
    require(all(r["phase"] in ("canary", "cohort") for r in runs), "Unknown phase")
    cohort = [r for r in runs if r["phase"] == "cohort"]
    require(all(type(r["repeat"]) is int for r in cohort), "Invalid repeat number")
    keys = [(r["arena"], r["harness"], r["repeat"]) for r in cohort]
    require(
        len(keys) == len(expected) and set(keys) == expected,
        "Cohort slots missing or duplicated",
    )
    output = {
        "schema_version": 1,
        "status": "incomplete",
        "metric_player": player,
        "metric": "Per-tournament mean native tertiary over edit rounds; baseline excluded",
        "repetition_unit": "independent tournament",
        "canary_excluded": [r["run_id"] for r in runs if r["phase"] == "canary"],
        "runs": [],
        "groups": {},
        "parity_claim": False,
        "interpretation": "Descriptive mean ± sample SEM overlap is not an equivalence test or official acceptance. Hashes bind producer reports and detect changes; they do not independently authenticate a provider or tournament.",
    }
    configs, metadata_hashes, request_ids, response_ids = {}, set(), set(), set()
    for run in cohort:
        require(
            run["status"] in ("completed", "failed", "not_run"),
            "Unknown attempt status",
        )
        record = {k: run[k] for k in ("run_id", "arena", "harness", "repeat", "status")}
        record["evidence"] = run.get("evidence", {})
        if run["status"] != "completed":
            record["failure"] = run.get(
                "failure", "No completed run; retained in planned cohort"
            )
            output["runs"].append(record)
            continue
        evidence = run["evidence"]
        config = load_evidence(evidence["native_config"], root)
        metadata = load_evidence(evidence["metadata"], root)
        execution = load_evidence(evidence["execution"], root)
        ledger = load_evidence(evidence["provider_ledger"], root)
        provenance = load_evidence(evidence["provenance"], root)
        bound_files = ("native_config", "metadata", "provenance") + (
            ("verification",) if run["harness"] == "harbor" else ()
        )
        require(
            all(
                execution["evidence_sha256"][key] == evidence[key]["sha256"]
                for key in bound_files
            ),
            "Execution/evidence file binding mismatch",
        )
        require(execution["arena"] == run["arena"], "Execution arena mismatch")
        require(
            execution["metadata_tournament_id"] == metadata["tournament_id"],
            "Native tournament identity mismatch",
        )
        image = manifest["images"][run["arena"]]
        require(
            execution["image_id"] == provenance["image_id"] == image["image_id"],
            "Image identity mismatch",
        )
        require(
            provenance["run_id"] == execution["native_run_id"]
            and provenance["arena"] == run["arena"],
            "Native provenance identity mismatch",
        )
        require(
            provenance["upstream_commit"] == manifest["upstream_commit"],
            "Provenance upstream mismatch",
        )
        require(
            provenance["effective_config_sha256"] == canonical(config),
            "Provenance config mismatch",
        )
        workspace_source = (
            provenance["image_labels"]["org.codeclash.workspace-revision"]
            if run["harness"] == "harbor"
            else provenance["source_commit"]
        )
        require(workspace_source == image["source_commit"], "Arena source mismatch")
        require(
            execution["run_id"] == run["run_id"]
            and execution["harness"] == run["harness"],
            "Execution identity mismatch",
        )
        require(
            execution["returncode"] == 0 and execution["timed_out"] is False,
            "Failed execution marked completed",
        )
        require(
            execution["all_owned_containers_absent"] is True, "Cleanup not verified"
        )
        require(
            execution["upstream_commit"] == manifest["upstream_commit"],
            "Upstream pin mismatch",
        )
        require(
            execution["source_sha256"] == manifest["source_sha256"],
            "Source revision changed across runs",
        )
        # PvpTournament supplies this default before writing its metadata.
        initialized_config = {
            **config,
            "players": [{"commit_label": "", **player} for player in config["players"]],
        }
        require(
            canonical(metadata["config"]) == canonical(initialized_config),
            "Metadata/config mismatch",
        )
        previous = configs.setdefault(run["arena"], canonical(config))
        require(
            previous == canonical(config),
            "Agent/model/prompts/settings changed across matched runs",
        )
        require(
            evidence["metadata"]["sha256"] not in metadata_hashes,
            "Duplicate tournament evidence",
        )
        metadata_hashes.add(evidence["metadata"]["sha256"])
        require(config["game"]["name"].lower() == run["arena"], "Config arena mismatch")
        require(
            ledger["plan_sha256"] == execution["plan_sha256"],
            "Provider ledger plan mismatch",
        )
        players = config["players"]
        require(
            all(
                p["agent"] == "mini"
                and p["config"]["model"]["model_class"] == PROVIDER_CLASS
                for p in players
            ),
            "Requires real native Anthropic Mini models",
        )
        model_names = {p["config"]["model"]["model_name"] for p in players}
        provider_rows = [r for r in ledger["requests"] if r["run_id"] == run["run_id"]]
        require(
            provider_rows
            and all(
                r["status"] == "completed" and r.get("actual_nanodollars", 0) > 0
                for r in provider_rows
            ),
            "Missing/uncertain real provider usage",
        )
        require(
            {r["model"] for r in provider_rows} == model_names,
            "Provider model evidence mismatch",
        )
        for request in provider_rows:
            number, response_id = request["number"], request["response_id"]
            require(
                type(number) is int
                and number > 0
                and isinstance(response_id, str)
                and bool(response_id),
                "Missing provider request/response identity",
            )
            identity = (ledger["plan_sha256"], number)
            require(
                identity not in request_ids and response_id not in response_ids,
                "Reused provider request/response evidence",
            )
            request_ids.add(identity)
            response_ids.add(response_id)
            usage = request["usage"]
            require(
                all(
                    type(usage[k]) is int and usage[k] >= 0
                    for k in (
                        "input_tokens",
                        "output_tokens",
                        "cache_creation_input_tokens",
                        "cache_read_input_tokens",
                    )
                ),
                "Non-finite or invalid provider usage",
            )
            require(
                usage["output_tokens"] > 0
                and sum(
                    usage[k]
                    for k in (
                        "input_tokens",
                        "output_tokens",
                        "cache_creation_input_tokens",
                        "cache_read_input_tokens",
                    )
                )
                > 0
                and type(request["actual_nanodollars"]) is int,
                "Empty/invalid provider usage or cost",
            )
        require(
            sorted(execution["provider_request_numbers"])
            == sorted(r["number"] for r in provider_rows),
            "Execution/provider request binding mismatch",
        )
        rounds = config["tournament"]["rounds"]
        agents = {a["name"]: a for a in metadata["agents"]}
        require(
            set(agents) == {p["name"] for p in players}, "Missing native agent metadata"
        )
        for agent in agents.values():
            require(
                set(agent["agent_stats"]) == {str(r) for r in range(1, rounds + 1)},
                "Missing agent edit round",
            )
            require(
                all(
                    type(s["api_calls"]) is int and s["api_calls"] > 0
                    for s in agent["agent_stats"].values()
                ),
                "Edit round has no model calls",
            )
        expected_counts = Counter()
        for configured in players:
            expected_counts[configured["config"]["model"]["model_name"]] += sum(
                s["api_calls"]
                for s in agents[configured["name"]]["agent_stats"].values()
            )
        require(
            Counter(r["model"] for r in provider_rows) == expected_counts,
            "Provider/native model request counts disagree",
        )
        score = native_score(metadata, player, rounds)
        if run["harness"] == "harbor":
            verification = load_evidence(evidence["verification"], root)
            require(
                verification["status"] == "verified"
                and verification["diagnostic_only"] is False,
                "Harbor model evidence not verified",
            )
            require(verification["arena"] == run["arena"], "Verifier arena mismatch")
            require(
                verification["player_names"] == [p["name"] for p in players]
                and verification["edit_rounds"] == rounds
                and verification["baseline_in_metric"] is False,
                "Verifier task identity mismatch",
            )
            require(
                len(verification["rounds"]) == rounds + 1,
                "Verifier round count mismatch",
            )
            for number, verified in enumerate(verification["rounds"]):
                native = metadata["round_stats"][str(number)]
                require(
                    verified["round"] == number
                    and verified["winner"] == native["winner"]
                    and verified["scores"] == native["scores"],
                    "Verifier/native rounds disagree",
                )

            require(
                math.isclose(
                    verification["rewards"][f"{player}_mean_tertiary"],
                    score["score"],
                    abs_tol=1e-12,
                ),
                "Native/Harbor metric disagreement",
            )
        record.update(score)
        record["provider_generation_requests"] = len(provider_rows)
        record["provider_cost_usd"] = (
            sum(r["actual_nanodollars"] for r in provider_rows) / 1e9
        )
        output["runs"].append(record)
    if all(r["status"] == "completed" for r in output["runs"]):
        output["status"] = "complete_real_model_observations"
        for arena in arenas:
            scores = {
                h: {
                    r["repeat"]: r["score"]
                    for r in output["runs"]
                    if r["arena"] == arena and r["harness"] == h
                }
                for h in ("original", "harbor")
            }
            group = {
                h: moments(list(by_repeat.values())) for h, by_repeat in scores.items()
            }
            left, right = (
                group[h]["mean_plus_minus_sem"] for h in ("original", "harbor")
            )
            group["sem_ranges_overlap"] = max(left[0], right[0]) <= min(
                left[1], right[1]
            )
            left, right = (group[h]["observed_range"] for h in ("original", "harbor"))
            group["observed_ranges_overlap"] = max(left[0], right[0]) <= min(
                left[1], right[1]
            )
            group["paired_repeat_mse"] = statistics.mean(
                (score - scores["harbor"][repeat]) ** 2
                for repeat, score in scores["original"].items()
            )
            group["harbor_minus_original_mean"] = (
                group["harbor"]["mean"] - group["original"]["mean"]
            )
            output["groups"][arena] = group
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    report = summarize(manifest, args.manifest.resolve().parent)
    require(not args.output.exists(), "Refuse to overwrite an analysis artifact")
    require(
        args.output.name != "parity_experiment.json",
        "This descriptive report is not the official parity_experiment.json schema",
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"status": report["status"], "output": str(args.output)}))
    return 0 if report["status"] == "complete_real_model_observations" else 2


if __name__ == "__main__":
    raise SystemExit(main())
