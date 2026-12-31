"""Aggregate parity runs into a parity_experiment.json entry.

Per-run value = AIRS-Bench normalized score computed from the RAW metric with the adapter's
``normalized_score`` (same formula as upstream ``normalize_score_log``), lower-clipped at 0 only.
Outcomes are kept apart:
  scored      metrics.json holds a metric value
  invalid     the benchmark treats the submission as invalid / missing -> counts as 0 on both sides
  incomplete  infrastructure_error, or no result at all -> NOT counted as 0; aggregation stops
              (unless --allow-incomplete) and lists the runs, so they get rerun.
"""
import argparse, glob, json, math, os, re, statistics as st, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "airs_bench", "shared"))
import score as S

COUNTS = {"scored": 0, "invalid": 0}
INCOMPLETE = []

def key(s): return re.sub(r"[^a-z0-9]", "", s.lower())

def cfg_for(tasks_dir, name):
    for c in glob.glob(f"{tasks_dir}/*/tests/score_config.json"):
        cfg = json.load(open(c)); k = key(cfg["task_id"])
        if k == key(name) or k in key(name) or key(name) in k:
            return cfg
    raise SystemExit(f"no score_config for {name}")

def val(j, cfg, where):
    """-> normalized score (>=0) or None when the run is incomplete."""
    if "normalized_score" in j or "score" in j:
        COUNTS["scored"] += 1
        return max(S.normalized_score(float(j["score"]), cfg["worst"], cfg["sota"], cfg["optimal"]), 0.0)
    if "invalid_submission" in j:
        COUNTS["invalid"] += 1
        return 0.0
    INCOMPLETE.append((where, j.get("infrastructure_error", "no result")))
    return None

def load(harbor_jobs, orig_dir, tasks_dir):
    H, O, C = {}, {}, {}
    for g in harbor_jobs:
        for m in sorted(glob.glob(f"{g}/*/verifier/metrics.json")):
            t = re.sub(r"__[A-Za-z0-9]+$", "", os.path.basename(os.path.dirname(os.path.dirname(m))))
            cfg = cfg_for(tasks_dir, t); C[key(t)] = cfg
            v = val(json.load(open(m)), cfg, m)
            if v is not None: H.setdefault(key(t), []).append(v)
    for d in sorted(glob.glob(f"{orig_dir}/*/run*")):
        up = d.split("/")[-2]; cfg = cfg_for(tasks_dir, up)
        m = os.path.join(d, "metrics.json")
        if os.path.exists(m): j = json.load(open(m))
        elif os.path.exists(os.path.join(d, "reward.txt")) and open(os.path.join(d, "reward.txt")).read().strip() == "0":
            j = {"invalid_submission": "no submission (legacy run without metrics.json)"}
        else: j = {}
        v = val(j, cfg, d)
        if v is not None: O.setdefault(up, []).append(v)
    out = {}
    for up, ov in O.items():
        hk = [k for k in H if key(up).startswith(k)]
        if hk: out[up] = (ov, H[hk[0]])
    return out

def ms(xs):
    m = sum(xs) / len(xs)
    se = st.stdev(xs) / math.sqrt(len(xs)) if len(xs) > 1 else float("nan")
    return f"{m:.3f} +/- {se:.3f}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--harbor-jobs", required=True); ap.add_argument("--orig-dir", required=True)
    ap.add_argument("--model", required=True); ap.add_argument("--agent", required=True)
    ap.add_argument("--tasks-dir", required=True); ap.add_argument("--allow-incomplete", action="store_true"); ap.add_argument("--date", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = load(a.harbor_jobs.split(","), a.orig_dir, a.tasks_dir)
    print("outcomes:", COUNTS, "incomplete:", len(INCOMPLETE))
    for w, e in INCOMPLETE: print("  INCOMPLETE", w, str(e)[:100])
    if INCOMPLETE and not a.allow_incomplete: sys.exit("incomplete runs: rerun them before aggregating")
    metrics = []
    for up in sorted(data):
        ov, hv = data[up]
        metrics.append({"benchmark_name": "AIRS-Bench", "metric": f"normalized score (unclipped above) - {up}",
                        "original": ms(ov), "harbor": ms(hv), "original_runs": [round(x, 4) for x in ov],
                        "harbor_runs": [round(x, 4) for x in hv]})
    n = min(len(v[0]) for v in data.values())
    orun = [sum(v[0][i] for v in data.values()) / len(data) for i in range(n)]
    hrun = [sum(v[1][i] for v in data.values()) / len(data) for i in range(n)]
    metrics.insert(0, {"benchmark_name": "AIRS-Bench", "metric": f"normalized score (unclipped above), mean over {len(data)} tasks",
                       "original": ms(orun), "harbor": ms(hrun), "original_runs": [round(x, 4) for x in orun],
                       "harbor_runs": [round(x, 4) for x in hrun]})
    entry = {"adapter_name": "airs-bench", "agent": a.agent, "model": a.model, "date": a.date,
             "adapted_benchmark_size": 20, "parity_benchmark_size": len(data), "number_of_runs": n,
             "notes": None, "original_parity_repo": None, "adapter_pr": [], "dataset_pr": [], "parity_pr": [],
             "metrics": metrics}
    json.dump(entry, open(a.out, "w"), indent=2)
    print(json.dumps({m["metric"][:75]: (m["original"], m["harbor"]) for m in metrics}, indent=1))

if __name__ == "__main__":
    main()
