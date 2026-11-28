"""Collect parity scores from both sides and check the overlap criterion.

Original side: one folder per run written by parity/run_original.py
(``settings.json`` and ``results.jsonl``).
Harbor side: one Harbor job directory per run; per trial ``result.json``,
``verifier/score.json`` (written by tests/judge.py), ``agent/request_meta.json``
and ``agent/translation.txt`` (written by the ltb-direct agent), and the answer
file Harbor collected, ``artifacts/app/output/translation.txt``. When items
without a valid score were run again in a second job, give both directories
joined by a comma (``jobs/run1,jobs/run1-retry``), the run's own job first: a
later directory only fills items that have no valid score yet.

From the adapter folder:

    python3 parity/collect_parity.py --ids parity/parity_ids.txt \\
        --original parity-experiments/original/run_{1,2,3,4,5} \\
        --harbor jobs/parity-run1 jobs/parity-run2,jobs/parity-run2-retry ... \\
        [--json parity-experiments/summary.json] [--export-dir parity-experiments/results_collection]

Metric per run (upstream scripts/41-score_leaderboard.py): pass rate (%), the
share of items whose every verification rule passed, over the id list.

What counts as a valid score:
- original: the item's record in results.jsonl (the runner writes it only after
  every call of the item returned);
- Harbor: the agent recorded that the reply arrived (``outcome`` ``ok``), the
  answer file Harbor collected is byte for byte the reply the agent recorded,
  the verifier wrote score.json for that text, and Harbor marked the reward
  valid; a trial that also recorded an error counts only when Harbor's reward
  is there and equals score.json's (listed as a warning).
A cut-off last line of results.jsonl (a run stopped while writing) leaves that
item unscored.
Both sides' per-rule records are re-checked: each verdict is upstream's
``parse_verdict`` of the judge reply, an empty translation fails every rule
without a judge call, and an item passes only when all its rules pass.

The data are complete when each side has the same number of runs (at least 2);
every run scored every item of the id list (original runs record the hash of
their id list); every item was judged on the same rules everywhere; both sides
used one upstream commit, translation model, judge model, API base URL and
OpenAI SDK version; the Harbor agent and the Harbor verifier called the same API
base URL; the Harbor trials used one Harbor version and one agent version, and
every attempt of an item ran on the same task files; across both sides the API
reported at most one model name for the translation model and one for the judge
(a served name differs from the requested one when the endpoint routes it); and
no run, job or trial is given twice.
Scores are exact fractions. Parity is claimed only when the data are complete
and the run ranges overlap: max(A) >= min(B) and max(B) >= min(A)
(docs/adapters.mdx). Mean +- sample SEM, SEM = sqrt(sum((x - mean)^2) / (n (n - 1))).

Exit code: 0 = complete and matching, 1 = incomplete, 2 = wrong command line,
3 = complete but the ranges do not overlap.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from last_translation.adapter import read_id_list
from last_translation.upstream import parse_verdict

PROVENANCE = ("upstream_commit", "model", "judge_model", "api_base", "openai_version")
GRADED_ANSWER = Path("artifacts") / "app" / "output" / "translation.txt"
AGENT_REPLY = Path("agent") / "translation.txt"


class DataError(Exception):
    """A file that exists but does not hold what the collector expects."""


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError(f"{path}: not readable JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise DataError(f"{path}: expected a JSON object")
    return data


def check_rules(where: str, translation: str, rules: list, passed: bool) -> tuple[str, ...]:
    """Re-check one item's per-rule record; return its rule texts."""
    if not isinstance(rules, list) or not rules:
        raise DataError(f"{where}: no per-rule results")
    for r in rules:
        if not isinstance(r, dict) or not isinstance(r.get("rule"), str) or not isinstance(r.get("pass"), bool):
            raise DataError(f"{where}: a rule result has no rule text or no true/false verdict")
        if translation == "":
            if r.get("reply") is not None or r["pass"]:
                raise DataError(f"{where}: an empty translation must fail every rule without a judge call")
        elif r["pass"] != parse_verdict(r.get("reply")):
            raise DataError(f"{where}: verdict {r['pass']} is not upstream's reading of reply {r.get('reply')!r}")
    if passed != all(r["pass"] for r in rules):
        raise DataError(f"{where}: the item verdict disagrees with its rule verdicts")
    return tuple(r["rule"] for r in rules)


def _empty_run(name: str) -> dict:
    return {"name": name, "scored": {}, "unscored": {}, "rules": {}, "provenance": set(), "served": set(),
            "judge_served": set(), "notes": [], "warnings": [], "ids": [], "checksums": {}, "agents": set(),
            "harbor_versions": set(), "extra": [], "attempts": []}


def original_run(run_dir: Path, ids: list[int], ids_sha: str) -> dict:
    run = _empty_run(run_dir.name)
    run["ids"].append(f"original:{run_dir.resolve()}")
    settings = _json(run_dir / "settings.json")
    if settings.get("ids_sha256") != ids_sha:
        run["notes"].append("was run with a different id list than --ids")
    prov = tuple(settings.get(k) for k in PROVENANCE)
    if all(prov):
        run["provenance"].add(prov)
    else:
        run["notes"].append(f"settings.json lacks one of {PROVENANCE}")
    res = run_dir / "results.jsonl"
    # bytes split on b"\n" only: records keep U+2028/U+2029/U+0085 raw, and a record cut
    # off inside a character must not stop the collection
    lines = [x for x in res.read_bytes().split(b"\n") if x] if res.is_file() else []
    wanted = set(ids)
    for n, line in enumerate(lines, 1):
        try:
            rec = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            if n == len(lines):
                run["warnings"].append("last line of results.jsonl is cut off; that item counts as not scored")
                break
            raise DataError(f"{res}:{n}: not valid JSON ({exc})") from exc
        if not isinstance(rec, dict):
            raise DataError(f"{res}:{n}: not a JSON object")
        item = rec.get("id")
        if item not in wanted:
            run["extra"].append(item)
            continue
        if item in run["scored"]:
            raise DataError(f"{res}: item {item} appears more than once")
        translation = rec.get("translation")
        if not isinstance(translation, str) or not isinstance(rec.get("pass"), bool):
            raise DataError(f"{res}:{n}: no translation text or no item verdict")
        run["rules"][item] = check_rules(f"{res}:{n}", translation, rec.get("rules"), rec["pass"])
        run["scored"][item] = rec["pass"]
        run["attempts"].append({"item": item, "counted": True})
        if rec.get("served_model"):
            run["served"].add(rec["served_model"])
        run["judge_served"].update(m for m in rec.get("judge_served_models") or [] if m and m != "None")
    for item in ids:
        if item not in run["scored"]:
            run["unscored"][item] = "no record in results.jsonl"
    return run


def harbor_trial(trial: Path, result: dict) -> tuple[dict | None, str, dict, dict]:
    """(score, reason it is not counted, agent request record, verifier report) of one trial."""
    exc = (result.get("exception_info") or {}).get("exception_type")
    meta_file = trial / "agent" / "request_meta.json"
    meta = _json(meta_file) if meta_file.is_file() else {}
    score_file = trial / "verifier" / "score.json"
    report = _json(score_file) if score_file.is_file() else {}
    if meta.get("outcome") != "ok":
        return None, exc or f"agent outcome {meta.get('outcome')!r}", meta, report
    if not report:
        return None, exc or "no verifier score", meta, report
    graded, reply = trial / GRADED_ANSWER, trial / AGENT_REPLY
    if not graded.is_file() or not reply.is_file() or graded.read_bytes() != reply.read_bytes():
        return None, "the collected answer file is not the reply the agent recorded", meta, report
    if report.get("translation") != graded.read_bytes().decode("utf-8", errors="replace").rstrip("\n"):
        return None, "the verifier scored a different text than the collected answer file", meta, report
    if not exc and result.get("reward_valid") is not True:
        return None, "reward marked invalid", meta, report
    if report.get("reward") not in (0, 1):
        raise DataError(f"{score_file}: reward is not 0 or 1")
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    if exc and reward is None:
        return None, f"{exc} and no reward recorded by Harbor", meta, report
    if reward is not None and float(reward) != float(report["reward"]):
        raise DataError(f"{trial}: Harbor's reward {reward} differs from score.json's {report['reward']}")
    passed = report["reward"] == 1
    rules = check_rules(str(score_file), report["translation"], report.get("rules"), passed)
    return {"pass": passed, "rules": rules}, "", meta, report


def harbor_job(job_dir: Path, wanted: set[int]) -> dict:
    job = _empty_run(job_dir.name)
    job_record = _json(job_dir / "result.json") if (job_dir / "result.json").is_file() else {}
    job["job_id"], job["started_at"] = job_record.get("id"), job_record.get("started_at")
    job["ids"].append(f"job:{job['job_id'] or job_dir.resolve()}")
    job["failed"] = {}
    seen: set[int] = set()
    for trial in sorted(p for p in job_dir.iterdir() if p.is_dir()):
        if not (trial / "result.json").is_file():
            continue
        result = _json(trial / "result.json")
        name = result.get("task_name") or ""
        if "__" not in name:
            raise DataError(f"{trial}/result.json: task_name {name!r} is not an LTB task")
        item = int(name.rsplit("__", 1)[1])
        job["ids"].append(f"trial:{result.get('id') or trial.resolve()}")
        if item not in wanted:
            job["extra"].append(item)
            continue
        if item in seen:
            raise DataError(f"{job_dir}: more than one trial for item {item}; use one trial per task per job")
        seen.add(item)
        job["checksums"].setdefault(item, set()).add(result.get("task_checksum"))
        score, why, meta, report = harbor_trial(trial, result)
        exc = (result.get("exception_info") or {}).get("exception_type")
        job["attempts"].append({"job": job_dir.name, "item": item, "counted": score is not None,
                                "reason": why or None, "exception": exc})
        if meta:
            job["agents"].add(meta.get("agent"))
            job["harbor_versions"].add(meta.get("harbor_version"))
            prov = (meta.get("upstream_commit"), meta.get("model"), report.get("judge_model"),
                    meta.get("api_base"), meta.get("openai_version"))
            if report and all(prov):
                job["provenance"].add(prov)
            if report.get("judge_api_base") and meta.get("api_base") and report["judge_api_base"] != meta["api_base"]:
                job["notes"].append(f"item {item}: the agent called {meta['api_base']}, "
                                    f"the verifier {report['judge_api_base']}")
        if score is None:
            job["failed"][item] = why
            continue
        if exc:
            job["warnings"].append(f"item {item}: counted; the reply was delivered and scored, "
                                   f"and the trial also recorded {exc}")
        job["scored"][item] = score["pass"]
        job["rules"][item] = score["rules"]
        if meta.get("served_model"):
            job["served"].add(meta["served_model"])
        job["judge_served"].update(r["served_model"] for r in report["rules"] if r.get("served_model"))
    return job


def harbor_run(job_dirs: list[Path], ids: list[int]) -> dict:
    run = _empty_run(",".join(d.name for d in job_dirs))
    failed: dict[int, str] = {}
    previous = None
    for job_dir in job_dirs:
        job = harbor_job(job_dir, set(ids))
        if previous and job["started_at"] and previous[1] and job["started_at"] < previous[1]:
            run["notes"].append(f"{job_dir.name} was started before {previous[0]}; give job folders in the order made")
        previous = (job_dir.name, job["started_at"])
        for key in ("provenance", "served", "judge_served", "agents", "harbor_versions"):
            run[key] |= job[key]
        for key in ("notes", "warnings", "ids", "extra", "attempts"):
            run[key] += job[key]
        for item, sums in job["checksums"].items():
            run["checksums"].setdefault(item, set()).update(sums)
        for item, passed in job["scored"].items():
            if item in run["scored"]:
                run["attempts"].append({"job": job_dir.name, "item": item, "counted": False,
                                        "reason": "a valid score from an earlier job counts"})
                continue
            run["scored"][item] = passed
            run["rules"][item] = job["rules"][item]
        for item, why in job["failed"].items():
            failed.setdefault(item, why)
    for item in ids:
        if item not in run["scored"]:
            run["unscored"][item] = failed.get(item, "no trial")
    return run


def pass_rate(run: dict, ids: list[int]) -> Fraction | None:
    if any(i not in run["scored"] for i in ids):
        return None
    return Fraction(100 * sum(run["scored"][i] for i in ids), len(ids))


def mean_sem(xs: list[Fraction]) -> tuple[float, float | None]:
    n = len(xs)
    mean = sum(xs) / n
    if n < 2:
        return float(mean), None
    return float(mean), math.sqrt(float(sum((x - mean) ** 2 for x in xs)) / (n * (n - 1)))


def _mean_sem_record(xs: list[Fraction]) -> dict | None:
    if not xs:
        return None
    mean, sem = mean_sem(xs)
    return {"mean": round(mean, 4), "sem": None if sem is None else round(sem, 4)}


def overlap(a: list[Fraction], b: list[Fraction]) -> bool:
    return max(a) >= min(b) and max(b) >= min(a)


def collect(ids_file: Path, original: list[Path], harbor: list[list[Path]]) -> dict:
    ids = read_id_list(ids_file)
    ids_sha = hashlib.sha256(ids_file.read_bytes()).hexdigest()
    orig = [original_run(d, ids, ids_sha) for d in original]
    harb = [harbor_run(dirs, ids) for dirs in harbor]
    problems: list[str] = []
    warnings: list[str] = []
    if len(orig) != len(harb) or len(orig) < 2:
        problems.append(f"need the same number of runs on each side, at least 2 (original {len(orig)}, harbor {len(harb)})")
    for side, runs in (("original", orig), ("harbor", harb)):
        for run in runs:
            if run["unscored"]:
                detail = ", ".join(f"{i} ({why})" for i, why in list(run["unscored"].items())[:10])
                problems.append(f"{side} {run['name']}: {len(run['unscored'])} of {len(ids)} items not scored: {detail}")
            if run["extra"]:
                problems.append(f"{side} {run['name']}: items outside the id list: {sorted(run['extra'])[:10]}")
            problems += [f"{side} {run['name']}: {note}" for note in run["notes"]]
            warnings += [f"{side} {run['name']}: {w}" for w in run["warnings"]]
    all_ids = [x for r in orig + harb for x in r["ids"]]
    if len(set(all_ids)) != len(all_ids):
        problems.append("the same run, job or trial was given more than once")
    for item in ids:
        texts = {r["rules"][item] for r in orig + harb if item in r["rules"]}
        if len(texts) > 1:
            problems.append(f"item {item}: judged on different rules in different runs")
        sums = set().union(*(r["checksums"].get(item, set()) for r in harb)) if harb else set()
        if len(sums) > 1 or None in sums:
            problems.append(f"item {item}: Harbor trials ran on different task files (or recorded no checksum)")
    for label, key in (("agent version", "agents"), ("Harbor version", "harbor_versions")):
        values = set().union(*(r[key] for r in harb)) if harb else set()
        if len(values) > 1 or None in values:
            problems.append(f"Harbor trials used more than one {label} (or recorded none): {sorted(map(str, values))}")
    prov = {side: set().union(*(r["provenance"] for r in runs)) if runs else set()
            for side, runs in (("original", orig), ("harbor", harb))}
    if not prov["original"] or not prov["harbor"]:
        problems.append(f"a side has no complete record of {PROVENANCE}")
    elif prov["original"] != prov["harbor"] or len(prov["original"]) != 1:
        problems.append(f"the sides did not use one and the same {PROVENANCE}: "
                        f"original {sorted(map(str, prov['original']))}, harbor {sorted(map(str, prov['harbor']))}")
    served, judge_served = {}, {}
    for side, runs in (("original", orig), ("harbor", harb)):
        served[side] = sorted(set().union(*(r["served"] for r in runs))) if runs else []
        judge_served[side] = sorted(set().union(*(r["judge_served"] for r in runs))) if runs else []
    for label, names in (("translation", served), ("judge", judge_served)):
        both = sorted(set(names["original"]) | set(names["harbor"]))
        if len(both) > 1:
            problems.append(f"the API reported more than one {label} model name: "
                            f"original {names['original']}, harbor {names['harbor']}")

    rates = {side: [pass_rate(r, ids) for r in runs] for side, runs in (("original", orig), ("harbor", harb))}
    comparable = (bool(rates["original"]) and bool(rates["harbor"])
                  and all(x is not None for x in rates["original"] + rates["harbor"]))
    match_ranges = overlap(rates["original"], rates["harbor"]) if comparable else None
    complete = not problems
    summary = {
        "complete": complete,
        "parity_match": bool(complete and match_ranges),
        "ranges_overlap": match_ranges,
        "problems": problems,
        "warnings": warnings,
        "n_items": len(ids),
        "ids_sha256": ids_sha,
        "provenance": {side: [dict(zip(PROVENANCE, p)) for p in sorted(v, key=str)] for side, v in prov.items()},
        "served_models": served,
        "judge_served_models": judge_served,
    }
    for side, runs in (("original", orig), ("harbor", harb)):
        xs = [x for x in rates[side] if x is not None]
        summary[side] = {
            "pass_rate_pct_runs": [round(float(x), 4) if x is not None else None for x in rates[side]],
            "pass_rate_pct": _mean_sem_record(xs),
            "runs": [{"run": r["name"], "n_scored": len(r["scored"]), "unscored": {str(k): v for k, v in r["unscored"].items()},
                      "per_item": {str(i): r["scored"].get(i) for i in ids}, "attempts": r["attempts"]} for r in runs],
        }
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ids", type=Path, required=True)
    ap.add_argument("--original", type=Path, nargs="+", required=True)
    ap.add_argument("--harbor", nargs="+", required=True, help="job dir per run; retry jobs joined by commas")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--export-dir", type=Path)
    args = ap.parse_args(argv)
    harbor = [[Path(p) for p in spec.split(",") if p] for spec in args.harbor]
    for p in [args.ids, *args.original, *(d for dirs in harbor for d in dirs)]:
        if not p.exists():
            ap.error(f"{p} does not exist")
    if args.json and args.json.exists():
        args.json.unlink()
    try:
        s = collect(args.ids, args.original, harbor)
    except (DataError, OSError, ValueError) as exc:
        print(f"collection stopped: {exc}", file=sys.stderr)
        return 1
    if args.export_dir:
        args.export_dir.mkdir(parents=True, exist_ok=True)
        for side in ("original", "harbor"):
            for i, run in enumerate(s[side]["runs"], 1):
                rec = {"side": side, "trial": i, "pass_rate_pct": s[side]["pass_rate_pct_runs"][i - 1], **run}
                (args.export_dir / f"result_{side}_trial{i}.json").write_text(json.dumps(rec, indent=2) + "\n")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(s, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for side in ("original", "harbor"):
        agg = s[side]["pass_rate_pct"]
        shown = f"{agg['mean']:.2f} +- {agg['sem']:.2f}" if agg and agg["sem"] is not None else str(agg)
        print(f"{side:9s} pass rate {shown}  per run {s[side]['pass_rate_pct_runs']}")
    print(f"range overlap{'' if s['complete'] else ' (provisional)'}: {s['ranges_overlap']}")
    for w in s["warnings"]:
        print("warning:", w)
    if s["parity_match"]:
        print("PARITY MATCH: data complete and the run ranges overlap")
        return 0
    if s["complete"]:
        print("NO MATCH: data complete, but the run ranges do not overlap")
        return 3
    print("INCOMPLETE, no parity claim possible:")
    for p in s["problems"]:
        print("  -", p)
    return 1


if __name__ == "__main__":
    sys.exit(main())
