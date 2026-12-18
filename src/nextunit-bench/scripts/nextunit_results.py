"""Turn a Harbor job of NextUnit-Bench tasks into the benchmark's own numbers.

    python scripts/nextunit_results.py score  JOB_DIR [--nextunit-repo PATH] [--out RESULTS.csv]
        Collects every trial's /logs/verifier/metrics.json, writes RESULTS.csv (dataset,fold,status,E) and runs the
        benchmark's scoring (``python -m nextunit.eval score``): S per fold, S24 and S_noshortcut with their 95%
        bootstrap intervals over datasets. Folds without a result count as failed only when --missing-as-failed is
        given; otherwise the aggregate is reported only once all 58 folds are present (as upstream). A trial whose
        agent hit Harbor's 7,200 s timeout counts as failed (DEVELOPMENT_WALL_TIMEOUT, S = 0), as in the original
        runner, even though Harbor scores the workspace it collected (its mean reward includes those scores).

    python scripts/nextunit_results.py check-oracle JOB_DIR [--nextunit-repo PATH]
        For an oracle job: every fold's loss E must equal the shipped constant-predictor reference
        (nextunit/benchmark/reference_scores.csv, predictor "constant") to a relative tolerance of 1e-12, the same
        test as the benchmark's self-check. Exit status 0 only if every collected fold matches.

Run with any Python 3.11+; the scoring step needs numpy and pandas (``uv run --no-project --with numpy --with pandas ...``).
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
from nextunit_bench.adapter import ensure_repo  # noqa: E402

TOLERANCE = 1e-12


def agent_timed_out(metrics: Path) -> bool:
    """Harbor's trial result (next to verifier/) records an AgentTimeoutError when the agent ran out of time."""
    result = metrics.parent.parent / 'result.json'
    if not result.is_file():
        return False
    info = json.loads(result.read_text()).get('exception_info') or {}
    return info.get('exception_type') == 'AgentTimeoutError'


def collect(job: Path, upstream_timeouts: bool = True) -> dict[tuple[str, int], dict]:
    out = {}
    for path in sorted(job.rglob('verifier/metrics.json')):
        record = json.loads(path.read_text())
        if upstream_timeouts and agent_timed_out(path):
            record.update(status='failed', E=None, failure_category='DEVELOPMENT_WALL_TIMEOUT', harbor_S=record.get('S'))
        key = (record['dataset'], int(record['fold']))
        if 'S' not in record:
            print(f'warning: {path} has no score (verifier error: {record.get("error")})', file=sys.stderr)
            continue
        if key in out:
            print(f'warning: several trials of {key}; keeping {path}', file=sys.stderr)
        record['_path'] = str(path)
        out[key] = record
    return out


def reference(repo: Path, predictor: str) -> dict[tuple[str, int], float]:
    with open(repo / 'nextunit/benchmark/reference_scores.csv', newline='') as handle:
        return {(r['dataset'], int(r['fold'])): float(r['E']) for r in csv.DictReader(handle) if r['predictor'] == predictor}


def score(args) -> int:
    repo = ensure_repo(args.nextunit_repo, Path(tempfile.gettempdir()) / 'nextunit-bench-adapter')
    records = collect(args.job, upstream_timeouts=not args.keep_timed_out)
    timed_out = sum(r.get('failure_category') == 'DEVELOPMENT_WALL_TIMEOUT' for r in records.values())
    if timed_out:
        print(f'{timed_out} trial(s) hit the agent timeout and count as failed', file=sys.stderr)
    out = args.out or args.job / 'nextunit_results.csv'
    with open(out, 'w', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['dataset', 'fold', 'status', 'E'])
        for (dataset, fold), r in sorted(records.items()):
            writer.writerow([dataset, fold, r['status'], '' if r['E'] is None else repr(float(r['E']))])
        if args.missing_as_failed:
            with open(repo / 'nextunit/benchmark/baseline_B.csv', newline='') as base:
                for row in csv.DictReader(base):
                    if (row['dataset'], int(row['fold'])) not in records:
                        writer.writerow([row['dataset'], row['fold'], 'failed', ''])
    print(f'{len(records)} fold result(s) -> {out}', file=sys.stderr)
    return subprocess.call([sys.executable, '-m', 'nextunit.eval', 'score', str(out)], cwd=repo)


def check_oracle(args) -> int:
    repo = ensure_repo(args.nextunit_repo, Path(tempfile.gettempdir()) / 'nextunit-bench-adapter')
    expected, records = reference(repo, 'constant'), collect(args.job)
    rows, ok = [], True
    for key, r in sorted(records.items()):
        want, got = expected[key], r['E']
        match = got is not None and math.isclose(float(got), want, rel_tol=TOLERANCE, abs_tol=0.0)
        ok &= match
        rows.append({'dataset': key[0], 'fold': key[1], 'E': got, 'reference_E': want, 'match': match,
                     'S': r['S'], 'sandbox': r.get('sandbox')})
    print(json.dumps({'folds': len(rows), 'matching': sum(r['match'] for r in rows),
                      'all_match': ok and bool(rows), 'rows': rows}, indent=1))
    return 0 if ok and rows else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('score', 'check-oracle'):
        p = sub.add_parser(name)
        p.add_argument('job', type=Path)
        p.add_argument('--nextunit-repo', type=Path, default=None)
        if name == 'score':
            p.add_argument('--out', type=Path, default=None)
            p.add_argument('--missing-as-failed', action='store_true')
            p.add_argument('--keep-timed-out', action='store_true',
                           help="score timed-out trials as Harbor does (default: failed, as the original runner)")
    args = parser.parse_args(argv)
    return score(args) if args.command == 'score' else check_oracle(args)


if __name__ == '__main__':
    sys.exit(main())
