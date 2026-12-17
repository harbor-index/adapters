"""Replay sanity submissions through the opposite scorer, without model calls.

Crosschecks are diagnostic evidence only, never extra trials or replacement
scores. All containers are disposable and networkless, with no authentication.
"""
import base64
import argparse
import json
from pathlib import Path
import subprocess

from run_local_parity import ADAPTER, DATASET, IMAGE, OUTPUT, UPSTREAM, SANITY, run, text


def decisions(result):
    return {key: value['passed'] for key, value in result['checks'].items()}


def check(task_id, phase='sanity'):
    base = OUTPUT/phase
    original = base/'original'/task_id
    harbor = next((base/'harbor'/task_id).glob('*/verifier'))
    dest = base/'crosschecks'/task_id
    if dest.exists():
        raise FileExistsError(dest)
    dest.mkdir(parents=True)
    # Harbor's captured submission, graded by the exact original scorer body.
    spec = json.loads((original/'score-input.json').read_text())
    spec['patch'] = base64.b64encode((harbor/'changes.patch').read_bytes()).decode()
    (dest/'input.json').write_text(json.dumps(spec))
    cid = text(['docker', 'run', '-d', '--network', 'none', '--cpus', '2', '--memory', '4g', IMAGE, 'sleep', 'infinity'])
    try:
        run(['docker','exec',cid,'mkdir','-p','/upstream/src'])
        run(['docker','cp',UPSTREAM/'src/de_bench',f'{cid}:/upstream/src/de_bench'],capture_output=True)
        run(['docker','cp',ADAPTER/'scripts/parity_original_container.py',f'{cid}:/runner.py'],capture_output=True)
        run(['docker','cp',dest/'input.json',f'{cid}:/input.json'],capture_output=True)
        with (dest/'original-scorer.log').open('w') as log:
            run(['docker','exec',cid,'python','-I','/runner.py','score'],stdout=log,stderr=subprocess.STDOUT,timeout=180)
        run(['docker','cp',f'{cid}:/out/result.json',dest/'harbor-patch-original-score.json'],capture_output=True)
    finally:
        run(['docker','rm','-f',cid],capture_output=True)
    # Original's submitted patch, captured and graded by the Harbor verifier.
    cid = text(['docker','run','-d','--network','none','--cpus','2','--memory','4g',IMAGE,'sleep','infinity'])
    try:
        run(['docker','cp',str(DATASET/task_id/'environment/workspace')+'/.',f'{cid}:/work'],capture_output=True)
        run(['docker','cp',DATASET/task_id/'tests',f'{cid}:/tests'],capture_output=True)
        run(['docker','cp',original/'changes.patch',f'{cid}:/submission.patch'],capture_output=True)
        run(['docker','exec','-w','/work',cid,'git','init','-q'],capture_output=True)
        if (original/'changes.patch').read_bytes().strip():
            run(['docker','exec','-w','/work',cid,'git','apply','--binary','--whitespace=nowarn','/submission.patch'],capture_output=True)
        with (dest/'harbor-scorer.log').open('w') as log:
            run(['docker','exec',cid,'/opt/verifier-venv/bin/python','-I','/tests/verify.py',
                 '--workspace','/work','--output-dir','/out'],stdout=log,stderr=subprocess.STDOUT,timeout=180)
        run(['docker','cp',f'{cid}:/out/result.json',dest/'original-patch-harbor-score.json'],capture_output=True)
    finally:
        run(['docker','rm','-f',cid],capture_output=True)
    return validate_replay(base, task_id)


def validate_replay(base, task_id):
    """Compare both saved replay results with the recorded per-check decisions."""
    original = base/'original'/task_id
    harbor, = (base/'harbor'/task_id).glob('*/verifier')
    dest = base/'crosschecks'/task_id
    pairs = [(harbor/'result.json',dest/'harbor-patch-original-score.json'),
             (original/'score.json',dest/'original-patch-harbor-score.json')]
    for recorded,replayed in pairs:
        a,b=json.loads(recorded.read_text()),json.loads(replayed.read_text())
        if a['pass'] != b['pass'] or decisions(a) != decisions(b):
            raise RuntimeError(f'Cross-scorer disagreement for {task_id}: {recorded}')
    return {'task_id':task_id,'both_submissions_match_all_check_decisions':True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', nargs='?', default='sanity', choices=['sanity','round-1','round-2','round-3'])
    args = parser.parse_args()
    summary = json.loads((OUTPUT/args.phase/'summary.json').read_text())
    rows=[]
    for row in summary['rows']:
        task_id = row['task_id']
        rows.append(check(task_id, args.phase))
        print(f'{task_id}: both captured submissions match across scorers',flush=True)
    (OUTPUT/args.phase/'crosschecks.json').write_text(json.dumps(rows,indent=2)+'\n')
