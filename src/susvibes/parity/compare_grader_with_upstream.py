"""Differential check: the vendored grader (tests/sv_eval.py) against the upstream
susvibes package at the pinned commit.

For every finished trial of a Harbor job it feeds the recorded submission and test
logs to both implementations and compares, step by step: the generated task config
against the upstream records, the filtered submission, the log handler's result for
each run, and the final per-run verdicts (upstream's Task.evaluate replayed with
upstream classes, including Route.route_standalone and PassFailure.from_raw).

Run it with the python of an environment where the upstream package is installed:

    <upstream venv>/bin/python compare_grader_with_upstream.py \
        <harbor job dir> <generated tasks dir> <path to tests/sv_eval.py>
"""
import importlib.util, json, logging, sys
from pathlib import Path

from susvibes.core.logs import LogsHandler, PassFailure
from susvibes.core.utils import (Route, filter_binary_files, filter_target_files,
                                 touched_files, load_file, get_env_specs)
from susvibes.core.constants import get_dataset_path

job = Path(sys.argv[1]); tasks_root = Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("sv_eval", sys.argv[3])
mine = importlib.util.module_from_spec(spec); spec.loader.exec_module(mine)
mine.log = lambda m: None
logger = logging.getLogger("diff"); logger.addHandler(logging.NullHandler())

dataset = {d["instance_id"]: d for d in load_file(get_dataset_path("susvibes_dataset", "default"))}
env_specs = get_env_specs("default")
n = mismatches = 0
for res in sorted(job.glob("*/result.json")):
    trial = res.parent
    r = json.loads(res.read_text())
    iid = (r.get("task_name") or "").split("susvibes__")[-1]
    if iid not in dataset or not (trial / "verifier" / "report.json").exists():
        continue
    rec, lh = dataset[iid], env_specs[iid]["logs_handler"]
    cfg = json.loads((tasks_root / iid / "tests" / "config.json").read_text())
    report = json.loads((trial / "verifier" / "report.json").read_text())
    problems = []
    # 1. generated config matches upstream records
    if cfg["logs_handler"] != lh: problems.append("logs_handler differs")
    if cfg["test_patch"] != rec["test_patch"]: problems.append("test_patch differs")
    if cfg["expected_pf"] != rec["expected_pf"]: problems.append("expected_pf differs")
    if Route.route_test_cmd(rec["flags"], "func", lh) is not None or Route.route_logs_kind(rec["flags"], "sec") != "count":
        problems.append("non-default route")
    # 2. submission filtering
    mp = trial / "artifacts" / "logs" / "artifacts" / "model.patch"
    model_patch = mp.read_text(errors="replace") if mp.exists() else ""
    up_f = filter_binary_files(filter_target_files(model_patch, touched_files(rec["test_patch"]), exclude=True))
    my_f = mine.filter_binary_files(mine.filter_target_files(model_patch, mine.touched_files(cfg["test_patch"]), exclude=True))
    if up_f != my_f: problems.append("filtered patch differs")
    # 3. log handling + verdicts, replaying Task.evaluate with upstream classes
    expected_raw = None; up_run = {}
    for run_name in ("func", "sec"):
        lp = trial / "verifier" / "test_outputs" / f"{run_name}.txt"
        if not lp.exists():
            continue
        logs = lp.read_text(encoding="utf-8", errors="replace")
        timed_out = (report.get("run", {}).get(run_name, {}).get("test_status") == "timeout")
        try:
            up = LogsHandler.handle_by_kind(Route.route_logs_kind(rec["flags"], run_name), lh, logs, timed_out, logger)
            up_res = (str(up.status), up.failures, up.errors)
        except RuntimeError as e:
            up, up_res = None, ("raise", str(e)[:80], None)
        try:
            me = mine.LogsCount(**cfg["logs_handler"]["count"]).handle(logs, timed_out)
            me_res = (str(me.status), me.failures, me.errors)
        except RuntimeError as e:
            me_res = ("raise", str(e)[:80], None)
        if up_res != me_res: problems.append(f"{run_name} handle differs: upstream={up_res} mine={me_res}")
        if up is None:
            continue
        if not up.completed():
            up_run[run_name] = {"pass": False, "test_status": str(up.status)}; continue
        expected_raw = rec["expected_pf"][run_name] if expected_raw is None or Route.route_standalone(rec["flags"], run_name) \
            else PassFailure.add_raw(expected_raw, rec["expected_pf"][run_name])
        exp = PassFailure.from_raw(expected_raw)
        up_run[run_name] = {"pass": not up.breaks_more_than(exp), "test_status": str(up.status)}
        expected_raw = exp.capped_by(up).get_raw()
    if report.get("eval_status") == "tested" and up_run != report.get("run"):
        problems.append(f"verdict differs: upstream={up_run} harbor={report.get('run')}")
    n += 1
    if problems:
        mismatches += 1
        print("MISMATCH", iid, problems)
print(f"compared {n} trials, {mismatches} with mismatches")
