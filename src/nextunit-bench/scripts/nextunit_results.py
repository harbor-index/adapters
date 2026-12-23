"""Turn a Harbor job of NextUnit-Bench tasks into the benchmark's own numbers.

    python scripts/nextunit_results.py check-oracle JOB_DIR [--folds ...] [--attempt POLICY]
        For an oracle job: every requested fold must have exactly one selected trial with a score, and its loss E must
        equal the shipped constant-predictor reference (nextunit/benchmark/reference_scores.csv, predictor
        "constant") to a relative tolerance of 1e-12, the same test as the benchmark's self-check. ``all_match`` is
        true, and the exit status 0, only if every requested fold matches.

    python scripts/nextunit_results.py score JOB_DIR [--folds ...] [--attempt POLICY] [--missing-as-failed]
        Collects the selected trial of every requested fold, writes RESULTS.csv (dataset,fold,status,E), prints the
        mean fold S over the requested folds and runs the benchmark's scoring (``python -m nextunit.eval score``: S per
        fold, and S24 and S_noshortcut with their 95% bootstrap intervals once all 58 folds are present). A trial whose
        agent hit Harbor's 7,200 s timeout counts as failed (DEVELOPMENT_WALL_TIMEOUT, S = 0), as in the original
        runner, even though Harbor scores the workspace it collected (``--keep-timed-out`` keeps Harbor's score).

    python scripts/nextunit_results.py score-runner RUN_OUT --folds ...
        The same mean fold S from the original runner's trajectories (RUN_OUT/trajectories/<id>/result.json), with
        the same rules: timeouts and deployment failures score 0, infrastructure pauses are infrastructure failures.

Requested folds. By default they are the trials planned in JOB_DIR/lock.json (Harbor writes it when the job starts,
so trials that never ran are still requested); ``--folds cmapss-fold-1 NB1:2 ...`` or ``--all`` (the 52 generated
folds) overrides it. A requested fold fails the check when it has no trial, when its selected trial has no score (a
verifier error: metrics.json without S, or no metrics.json), or when the trial ended with a Harbor exception other
than the agent timeout (an infrastructure failure, e.g. NonZeroAgentExitCodeError). ``--missing-as-failed`` (score
only) counts such folds as failed (S = 0) instead of stopping.

Several trials of one fold (retries, reruns, n_attempts > 1) are resolved by ``--attempt``:
    error (default)  fail unless each fold has exactly one trial;
    first, latest    the trial that started first / last (Harbor's started_at, not the directory name);
    rerun            drop trials that ended in an infrastructure failure, then require exactly one remaining trial
                     (the rerun rule of the parity plan: an infrastructure failure is rerun and the rerun replaces it).

Exit status: 0 when every requested fold is resolved (and, for check-oracle, matches); 1 otherwise. Run with any
Python 3.11+; the scoring step needs numpy and pandas (``uv run --no-project --with numpy --with pandas ...``).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from nextunit_bench.adapter import BLOCKED_DATASETS, ORGANIZATION, Fold, ensure_repo  # noqa: E402

TOLERANCE = 1e-12
ATTEMPT_POLICIES = ('error', 'first', 'latest', 'rerun')
TIMEOUT = 'AgentTimeoutError'


def all_folds(repo: Path) -> list[tuple[str, int]]:
    with open(repo / 'nextunit/benchmark/baseline_B.csv', newline='') as handle:
        return sorted((r['dataset'], int(r['fold'])) for r in csv.DictReader(handle))


def fold_of(name: str, known: dict[str, tuple[str, int]]) -> tuple[str, int]:
    """'nextunit-bench/cmapss-fold-1', 'cmapss-fold-1' or 'CMAPSS:1' -> ('CMAPSS', 1)."""
    if ':' in name:
        dataset, fold = name.rsplit(':', 1)
        key = (dataset.strip().upper(), int(fold))
        if key not in known.values():
            raise SystemExit(f'unknown fold {name!r}')
        return key
    local = name.strip().removeprefix(ORGANIZATION + '/').lower()
    if local not in known:
        raise SystemExit(f'unknown task {name!r}')
    return known[local]


def requested_folds(job: Path | None, folds: list[str] | None, every: bool,
                    known: dict[str, tuple[str, int]]) -> set[tuple[str, int]]:
    if folds:
        return {fold_of(name, known) for name in folds}
    if every:
        return {key for key in known.values() if key[0] not in BLOCKED_DATASETS}
    lock = job / 'lock.json' if job else None
    if lock is None or not lock.is_file():
        raise SystemExit(f'{lock} not found: pass the requested folds with --folds or --all')
    names = [trial['task']['name'] for trial in json.loads(lock.read_text()).get('trials', [])]
    if not names:
        raise SystemExit(f'{lock} lists no trials: pass the requested folds with --folds or --all')
    return {fold_of(name, known) for name in names}


def workspace_handoff(trial: Path) -> str | None:
    """Status Harbor recorded for collecting /workspace (ok, empty, failed, skipped), or None without a manifest.
    Harbor creates the host directory before it downloads and keeps it when the download fails, so the verifier sees
    an empty /workspace either way; only this manifest, which stays on the host, tells the two apart."""
    manifest = trial / 'artifacts' / 'manifest.json'
    if not manifest.is_file():
        return None
    entries = [e for e in json.loads(manifest.read_text()) if e.get('source') == '/workspace']
    return entries[-1].get('status') if entries else None


def classify(trial: Path, known: dict[str, tuple[str, int]], upstream_timeouts: bool) -> dict:
    """One Harbor trial directory -> {fold, started_at, kind, record, reason}; kind is scored or infrastructure."""
    result = json.loads((trial / 'result.json').read_text())
    key = fold_of(result['task_name'], known)
    exception = (result.get('exception_info') or {}).get('exception_type')
    metrics = trial / 'verifier' / 'metrics.json'
    record = json.loads(metrics.read_text()) if metrics.is_file() else None
    out = {'fold': key, 'trial': trial.name, 'started_at': result.get('started_at') or '', 'exception': exception}
    if record is not None and (record.get('dataset'), int(record.get('fold', -1))) != key:
        return {**out, 'kind': 'infrastructure', 'reason': f'metrics.json is for {record.get("dataset")} fold '
                                                           f'{record.get("fold")}, the trial for {key[0]} fold {key[1]}'}
    if exception == TIMEOUT and upstream_timeouts:
        harbor_s = record.get('S') if record else None
        return {**out, 'kind': 'scored', 'record': {'dataset': key[0], 'fold': key[1], 'status': 'failed', 'E': None,
                                                    'S': 0.0, 'failure_category': 'DEVELOPMENT_WALL_TIMEOUT',
                                                    'harbor_S': harbor_s}}
    if exception not in (None, TIMEOUT):
        return {**out, 'kind': 'infrastructure', 'reason': f'trial ended with {exception}'}
    handoff = workspace_handoff(trial)
    if handoff not in (None, 'ok', 'empty'):
        return {**out, 'kind': 'infrastructure', 'reason': f'/workspace hand-off {handoff} (artifacts/manifest.json)'}
    if record is None:
        return {**out, 'kind': 'infrastructure', 'reason': 'no verifier/metrics.json'}
    if 'S' not in record:
        return {**out, 'kind': 'infrastructure', 'reason': f'verifier error: {record.get("error")}'}
    return {**out, 'kind': 'scored', 'record': record}


def collect(job: Path, requested: set[tuple[str, int]], known: dict[str, tuple[str, int]],
            attempt: str = 'error', upstream_timeouts: bool = True) -> tuple[dict, dict]:
    """Returns (records, problems): the selected scored record per requested fold, and a reason per requested fold
    that has none. Trials of folds that were not requested are ignored."""
    if attempt not in ATTEMPT_POLICIES:
        raise ValueError(f'attempt must be one of {ATTEMPT_POLICIES}')
    trials: dict[tuple[str, int], list[dict]] = {key: [] for key in requested}
    for path in sorted(p for p in job.iterdir() if (p / 'result.json').is_file() and (p / 'config.json').is_file()):
        entry = classify(path, known, upstream_timeouts)
        if entry['fold'] in trials:
            trials[entry['fold']].append(entry)
    records, problems = {}, {}
    for key, entries in sorted(trials.items()):
        if attempt == 'rerun' and entries:
            valid = [e for e in entries if e['kind'] != 'infrastructure']
            if not valid:
                problems[key] = (f'all {len(entries)} trial(s) are infrastructure failures (last: '
                                 f'{max(entries, key=lambda e: e["started_at"])["reason"]})')
                continue
            entries = valid
        if not entries:
            problems[key] = 'no trial'
            continue
        if len(entries) > 1:
            if attempt in ('error', 'rerun'):
                problems[key] = (f'{len(entries)} trials ({", ".join(e["trial"] for e in entries)}); choose one with '
                                 '--attempt first|latest|rerun')
                continue
            starts = sorted(e['started_at'] for e in entries)
            if not all(starts) or len(set(starts)) < len(starts):
                problems[key] = 'several trials without distinct started_at; cannot order them'
                continue
            entries = sorted(entries, key=lambda e: e['started_at'])
            entries = entries[:1] if attempt == 'first' else entries[-1:]
        chosen = entries[0]
        if chosen['kind'] != 'scored':
            problems[key] = f'{chosen["trial"]}: {chosen["reason"]}'
            continue
        records[key] = {**chosen['record'], '_trial': chosen['trial']}
    return records, problems


def mean_fold_s(records: dict, requested: set[tuple[str, int]]) -> float | None:
    """The parity metric: mean of the per-fold S over the requested folds (a fold without a completed result scores
    0, as a failed fold does in the benchmark)."""
    if not requested:
        return None
    return sum(float(records[k]['S']) if k in records and records[k].get('status') == 'completed' else 0.0
               for k in requested) / len(requested)


def reference(repo: Path, predictor: str) -> dict[tuple[str, int], float]:
    with open(repo / 'nextunit/benchmark/reference_scores.csv', newline='') as handle:
        return {(r['dataset'], int(r['fold'])): float(r['E']) for r in csv.DictReader(handle) if r['predictor'] == predictor}


def setup(args) -> tuple[Path, dict, set]:
    repo = ensure_repo(args.nextunit_repo, Path(tempfile.gettempdir()) / 'nextunit-bench-adapter')
    known = {Fold(d, f).local_id: (d, f) for d, f in all_folds(repo)}
    requested = requested_folds(getattr(args, 'job', None), args.folds, args.all, known)
    return repo, known, requested


def report_problems(problems: dict) -> None:
    for (dataset, fold), reason in sorted(problems.items()):
        print(f'error: {dataset} fold {fold}: {reason}', file=sys.stderr)


def score(args) -> int:
    repo, known, requested = setup(args)
    records, problems = collect(args.job, requested, known, args.attempt, upstream_timeouts=not args.keep_timed_out)
    report_problems(problems)
    if problems and not args.missing_as_failed:
        print(f'{len(problems)} of {len(requested)} requested fold(s) unresolved; fix them, choose --attempt, or pass '
              '--missing-as-failed', file=sys.stderr)
        return 1
    timed_out = sum(r.get('failure_category') == 'DEVELOPMENT_WALL_TIMEOUT' for r in records.values())
    out = args.out or args.job / 'nextunit_results.csv'
    with open(out, 'w', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['dataset', 'fold', 'status', 'E'])
        for dataset, fold in sorted(requested):
            r = records.get((dataset, fold), {'status': 'failed', 'E': None})
            writer.writerow([dataset, fold, r['status'], '' if r['E'] is None else repr(float(r['E']))])
    print(json.dumps({'requested_folds': len(requested), 'scored_folds': len(records), 'timed_out': timed_out,
                      'unresolved_counted_as_failed': len(problems), 'mean_fold_S': mean_fold_s(records, requested),
                      'results_csv': str(out)}, indent=1), file=sys.stderr)
    return subprocess.call([sys.executable, '-m', 'nextunit.eval', 'score', str(out)], cwd=repo)


def finite(value) -> float | None:
    """``value`` as a float if it is a finite number, else None (bools and strings are not scores)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def runner_labels(values: list[str]) -> tuple[str, dict[str, str]]:
    """``--label r1 --label CMAPSS=pilot``: a default label plus per-dataset overrides."""
    default, per_dataset = 'none', {}
    for value in values or []:
        if '=' in value:
            dataset, label = value.split('=', 1)
            per_dataset[dataset] = label
        else:
            default = value
    return default, per_dataset


def score_runner(args) -> int:
    repo, known, requested = setup(args)
    records, problems = {}, {}
    default_label, labels = runner_labels(args.label)
    for dataset, fold in sorted(requested):
        label = labels.get(dataset, default_label)
        path = args.run_out / 'trajectories' / f'{dataset}_f{fold}_{label}_r1' / 'result.json'
        if not path.is_file():
            problems[(dataset, fold)] = 'no result.json'
            continue
        result = json.loads(path.read_text())
        if result.get('status') not in ('completed', 'failed'):
            problems[(dataset, fold)] = f'infrastructure: status {result.get("status")} ({result.get("failure_category")})'
            continue
        if result['status'] == 'completed':
            S = finite(result.get('S'))
            if S is None:
                problems[(dataset, fold)] = f'completed fold with a missing or non-finite S ({result.get("S")!r})'
                continue
        else:
            S = 0.0  # a failed fold scores 0, as in the benchmark
        records[(dataset, fold)] = {**result, 'S': S}
    report_problems(problems)
    print(json.dumps({'requested_folds': len(requested), 'scored_folds': len(records),
                      'timed_out': sum(r.get('failure_category') == 'DEVELOPMENT_WALL_TIMEOUT' for r in records.values()),
                      'mean_fold_S': mean_fold_s(records, requested) if not problems else None}, indent=1))
    return 1 if problems else 0


def check_oracle(args) -> int:
    repo, known, requested = setup(args)
    expected = reference(repo, 'constant')
    records, problems = collect(args.job, requested, known, args.attempt)
    report_problems(problems)
    rows = []
    for key in sorted(requested):
        r = records.get(key)
        got = r.get('E') if r else None
        want = expected[key]
        match = got is not None and math.isclose(float(got), want, rel_tol=TOLERANCE, abs_tol=0.0)
        rows.append({'dataset': key[0], 'fold': key[1], 'E': got, 'reference_E': want, 'match': match,
                     'S': r.get('S') if r else None, 'sandbox': r.get('sandbox') if r else None,
                     'trial': r.get('_trial') if r else None, 'problem': problems.get(key)})
    matching = sum(row['match'] for row in rows)
    ok = bool(rows) and matching == len(rows)
    print(json.dumps({'requested_folds': len(rows), 'matching': matching, 'unresolved': len(problems),
                      'all_match': ok, 'rows': rows}, indent=1))
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('score', 'check-oracle', 'score-runner'):
        p = sub.add_parser(name)
        p.add_argument('run_out' if name == 'score-runner' else 'job', type=Path)
        p.add_argument('--nextunit-repo', type=Path, default=None)
        p.add_argument('--folds', nargs='+', default=None, help='requested folds (cmapss-fold-1 or CMAPSS:1)')
        p.add_argument('--all', action='store_true', help='request all generated folds (CFRP and MATWI excluded)')
        if name == 'score-runner':
            p.add_argument('--label', action='append', default=None,
                           help="the runner's label (RUN.json 'label'), default 'none'; repeat as DATASET=LABEL for "
                                "folds run under another label, e.g. --label r1 --label CMAPSS=pilot")
            continue
        p.add_argument('--attempt', choices=ATTEMPT_POLICIES, default='error',
                       help='how to resolve several trials of one fold (default: error)')
        if name == 'score':
            p.add_argument('--out', type=Path, default=None)
            p.add_argument('--missing-as-failed', action='store_true',
                           help='count unresolved folds as failed (S = 0) instead of stopping')
            p.add_argument('--keep-timed-out', action='store_true',
                           help="score timed-out trials as Harbor does (default: failed, as the original runner)")
    args = parser.parse_args(argv)
    if args.command == 'score-runner' and not (args.folds or args.all):
        parser.error('score-runner needs --folds or --all')
    return {'score': score, 'check-oracle': check_oracle, 'score-runner': score_runner}[args.command](args)


if __name__ == '__main__':
    sys.exit(main())
