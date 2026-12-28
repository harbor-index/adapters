#!/usr/bin/env python3
"""Grade `preds.json` from Original mini-swe-agent@2.4.6 runs via unmodified upstream `evaluate_foresight`.

Requires an environment with pinned upstream Foresight-SWE (`5c0f148228e132fb6fb2ee12e57956386ff027c1`)
installed (or pass `--upstream-dir` pointing at that checkout so `minisweagent` can be imported directly).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import copy
import json
import sys
import time
from pathlib import Path, PurePosixPath

import yaml

HELPER_NAMES = (
    "run_state.sh",
    "run_state_django.sh",
    "run_state_node.sh",
    "run_state_go.sh",
    "node_run_tests.sh",
    "go_run_tests.sh",
    "node_to_junit.py",
    "go_to_junit.py",
    "django_to_junit.py",
)


def main() -> None:
    ap = argparse.ArgumentParser(description="Grade Original preds.json via unmodified upstream evaluate_foresight.")
    ap.add_argument("--dataset", type=Path, required=True, help="Path to pinned verified.jsonl.")
    ap.add_argument("--upstream-dir", type=Path, required=True, help="Checkout of Foresight-SWE at pinned 5c0f148.")
    ap.add_argument("--out-dir", type=Path, required=True, help="Run directory containing preds.json.")
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent / "foresight_deepseek_parity.yaml")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()

    upstream_src = args.upstream_dir / "minisweagent" / "src"
    if upstream_src.is_dir():
        sys.path.insert(0, str(upstream_src))

    from minisweagent.environments import get_environment
    from minisweagent.evaluation.foresight import evaluate_foresight
    from minisweagent.run.extra.foresight import (
        get_foresight_image,
        load_instances,
        normalize_instances,
    )

    helper_dir = args.upstream_dir / "docker"
    cfg = yaml.safe_load(args.config.read_text(encoding="utf-8"))
    all_inst = normalize_instances(load_instances(str(args.dataset)))
    instances = {i["instance_id"]: i for i in all_inst}

    def start_eval_env(instance: dict):
        env_cfg = copy.deepcopy(cfg.get("environment", {}))
        env_cfg["image"] = get_foresight_image(instance, None, "docker_image")
        env_cfg["base_commit"] = None
        env_cfg["skip_git_reset"] = True
        env = get_environment(env_cfg, default_type="foresightDocker")
        out, _, _, rc = env.exec_run_with_timeout(
            f"cd /testbed && git checkout -f {instance['base_commit']} && git clean -fdq",
            timeout=300,
        )
        if rc != 0:
            env.cleanup()
            raise RuntimeError(f"checkout failed: {out}")
        for name in HELPER_NAMES:
            src = helper_dir / name
            if not src.is_file():
                continue
            if env.execute(f"test -f /usr/local/bin/{name}")["returncode"] == 0:
                env.copy_to_container(src, PurePosixPath(f"/usr/local/bin/{name}"))
                env.execute(f"chmod 755 /usr/local/bin/{name}")
        return env

    def eval_one(iid: str, patch: str) -> dict:
        inst_dir = args.out_dir / iid
        inst_dir.mkdir(parents=True, exist_ok=True)
        rep_path = inst_dir / "foresight_report.json"

        if not patch.strip():
            empty_rep = {
                iid: {
                    "resolved": False,
                    "anticipated": False,
                    "empty_patch": True,
                    "empty_pr1_junit": False,
                    "empty_ant_junit": False,
                    "pr1": {"pct": 0.0},
                    "p2p": {"pct": 0.0},
                    "anticipation": {"pct": 0.0},
                }
            }
            rep_path.write_text(json.dumps(empty_rep, indent=2) + "\n", encoding="utf-8")
            print(f"[EVAL] {iid}: EMPTY_PATCH -> res=False ant=False FRR=False", flush=True)
            return {"instance_id": iid, "resolved": False, "anticipated": False, "frr": False, "status": "EMPTY_PATCH"}

        t0 = time.time()
        env = start_eval_env(instances[iid])
        try:
            patch_file = inst_dir / "patch.diff"
            patch_file.write_text(patch, encoding="utf-8")
            try:
                env.apply_patch(patch_file)
            except Exception as exc:
                fail_rep = {
                    iid: {
                        "resolved": False,
                        "anticipated": False,
                        "patch_apply_error": str(exc),
                        "empty_pr1_junit": False,
                        "empty_ant_junit": False,
                    }
                }
                rep_path.write_text(json.dumps(fail_rep, indent=2) + "\n", encoding="utf-8")
                print(f"[EVAL] {iid}: PATCH_APPLY_ERROR ({exc}) -> FRR=False", flush=True)
                return {
                    "instance_id": iid,
                    "resolved": False,
                    "anticipated": False,
                    "frr": False,
                    "status": "PATCH_APPLY_ERROR",
                }

            status = evaluate_foresight(instances[iid], inst_dir, env, grade_mode="pr1")
            rep = json.loads(rep_path.read_text(encoding="utf-8"))[iid]
            res = bool(rep.get("resolved", False))
            ant = bool(rep.get("anticipated", False))
            frr = bool(res and ant)
            ep = bool(rep.get("empty_pr1_junit", False))
            ea = bool(rep.get("empty_ant_junit", False))
            print(
                f"[EVAL] {iid}: status={status} res={res} ant={ant} FRR={frr} "
                f"empty=({ep},{ea}) time={time.time()-t0:.1f}s",
                flush=True,
            )
            return {
                "instance_id": iid,
                "resolved": res,
                "anticipated": ant,
                "frr": frr,
                "empty_pr1_junit": ep,
                "empty_ant_junit": ea,
                "status": str(status),
            }
        finally:
            env.cleanup()

    preds = json.loads((args.out_dir / "preds.json").read_text(encoding="utf-8"))
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(eval_one, iid, preds[iid].get("model_patch", "")) for iid in sorted(preds)]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda x: x["instance_id"])
    n = len(results)
    n_frr = sum(1 for r in results if r["frr"])
    n_res = sum(1 for r in results if r["resolved"])
    n_ant = sum(1 for r in results if r["anticipated"])
    summary = {
        "n": n,
        "frr": n_frr / n if n else 0.0,
        "pr1_resolved": n_res / n if n else 0.0,
        "anticipation_resolved": n_ant / n if n else 0.0,
        "counts": {"frr": n_frr, "pr1": n_res, "ant": n_ant},
        "tasks": results,
    }
    (args.out_dir / "eval_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"=== EVAL SUMMARY ({args.out_dir.name}): n={n} | "
        f"FRR={n_frr}/{n} ({summary['frr']*100:.2f}%) | "
        f"PR1={n_res}/{n} ({summary['pr1_resolved']*100:.2f}%) | "
        f"ANT={n_ant}/{n} ({summary['anticipation_resolved']*100:.2f}%) ===",
        flush=True,
    )


if __name__ == "__main__":
    main()
