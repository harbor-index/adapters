"""Run three paired full rounds, with offline scorer checks between rounds.

Stops on any trial/configuration/quota/cross-scoring error. Never retries, changes
models, or overwrites attempts. Results remain local for review and publication.
"""
import fcntl
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

from crosscheck_local_parity import validate_replay
from run_local_parity import ADAPTER, MODEL, OUTPUT, SANITY, audit_pair, check_quota, verify_manifest, write


def stats(values):
    if len(values) != 3 or any(not 0 <= value <= 1 for value in values):
        raise ValueError('Require three complete binary-task rate measurements')
    return {'runs': values, 'mean': statistics.mean(values),
            'sample_sem': statistics.stdev(values) / math.sqrt(len(values))}


def crosscheck_phase(phase, expected, *, reuse):
    """Never overwrite a partial replay or trust a summary alone on resume."""
    base = OUTPUT/phase
    report = base/'crosschecks.json'
    log_path = OUTPUT/(phase+'-crosschecks.log')
    if not report.exists():
        if log_path.exists() or (base/'crosschecks').exists():
            raise RuntimeError(f'Partial cross-scoring checkpoint requires review: {phase}')
        with log_path.open('x') as log:
            subprocess.run([sys.executable, str(ADAPTER/'scripts/crosscheck_local_parity.py'), phase],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    elif not reuse:
        raise FileExistsError(report)
    rows = json.loads(report.read_text())
    if (len(rows) != len(expected) or {row['task_id'] for row in rows} != set(expected)
            or not all(row.get('both_submissions_match_all_check_decisions') is True for row in rows)):
        raise RuntimeError(f'Incomplete cross-scoring checkpoint: {phase}')
    for task_id in expected:
        validate_replay(base, task_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    lock = (OUTPUT/'full-run.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    verify_manifest()
    check_quota()
    crosscheck_phase('sanity', SANITY, reuse=True)
    for task_id in SANITY:
        audit_pair(task_id, 'sanity')
    measured = []
    for phase in ('round-1', 'round-2', 'round-3'):
        write(OUTPUT/'pipeline-status.json', {'status':'running','phase':phase,
              'pid':os.getpid(),'updated_at_unix':time.time()})
        with (OUTPUT/(phase+'-controller.log')).open('a' if args.resume else 'x') as log:
            subprocess.run([sys.executable,str(ADAPTER/'scripts/run_local_parity.py'),phase,
                            *(['--resume'] if args.resume else [])],
                           stdout=log,stderr=subprocess.STDOUT,check=True)
        summary = json.loads((OUTPUT/phase/'summary.json').read_text())
        if summary['n'] != 62 or len({r['task_id'] for r in summary['rows']}) != 62:
            raise RuntimeError('Incomplete full round')
        # Review each actual submission against both scorers before scaling.
        write(OUTPUT/'pipeline-status.json', {'status':'checking','phase':phase,
              'pid':os.getpid(),'updated_at_unix':time.time()})
        crosscheck_phase(phase, [row['task_id'] for row in summary['rows']], reuse=args.resume)
        disagreements = [r for r in summary['rows'] if r['original'] != r['harbor']]
        write(OUTPUT/phase/'checkpoint.json', {
            'all_actual_prompt_context_pairs_match': True,
            'all_submissions_match_across_scorers': True,
            'outcome_disagreements': disagreements,
            'interpretation': 'Different independently generated submissions can differ in outcome; '
                              'no scorer discrepancy on these submissions. This checkpoint is not '
                              'proof of statistical equivalence or a substitute for final trajectory review.'})
        measured.append(summary)
    original = stats([r['original_score'] for r in measured])
    harbor = stats([r['harbor_score'] for r in measured])
    matching = max(original['runs']) >= min(harbor['runs']) and max(harbor['runs']) >= min(original['runs'])
    write(OUTPUT/'formal-summary.json', {'model':MODEL,'codex_version':'0.163.0','effort':'medium',
          'dataset_size':62,'runs_per_side':3,'metric':'pass@1','original':original,'harbor':harbor,
          'run_ranges_overlap':matching,'scope':'local Docker on both sides with symmetric runtime adaptation',
          'billing_basis':'ChatGPT subscription; token usage recorded, monetary cost not inferred',
          'publication_status':'local results requiring review; not published parity acceptance'})
    write(OUTPUT/'pipeline-status.json', {'status':'complete','phase':'all-rounds',
          'run_ranges_overlap':matching,'updated_at_unix':time.time()})
    print('Three paired full rounds and all cross-scoring checks complete.',flush=True)


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        write(OUTPUT/'pipeline-status.json', {'status':'stopped','reason':str(error),
              'pid':os.getpid(),'updated_at_unix':time.time()})
        raise
