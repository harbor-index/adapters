"""Local paired experiment controller; no implicit retries or automatic model fallback.

Run with the isolated Harbor Python environment. Each command runs one bounded
phase, preserving artifacts; inspect sanity before launching round 1, and inspect
round 1 before rounds 2 and 3. All task executions use fresh Docker containers.
"""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
ADAPTER = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / 'tmp/de-bench-parity/upstream'
OUTPUT = ROOT / 'parity-experiments/de-bench-astra'
DATASET = OUTPUT / 'dataset'
IMAGE = 'de-bench-parity-codex:0.163.0'
MODEL = 'gpt-6-astra'
REMOTE_INSTRUCTIONS = '/parity-base-instructions.txt'
SANITY = ['task-upgrade-v2-a1b2c3', 'task-upgrade-v2-23f2a0',
          'task-upgrade-v2-2c5f8a', 'task-upgrade-v2-cosme01', 'task-upgrade-v2-dgfh01']


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n')


def run(argv, **kwargs):
    return subprocess.run([str(x) for x in argv], check=True, **kwargs)


def text(argv):
    return subprocess.check_output([str(x) for x in argv], text=True).strip()


def tasks():
    sys.path.insert(0, str(UPSTREAM / 'src'))
    from de_bench.tasks import load_tasks
    return {t.id: t for t in load_tasks(UPSTREAM) if t.world.name == 'upgrade-v2'}


def validate_sessions(paths, update_quota=True):
    contexts = []
    versions = []
    quota = None
    for path in paths:
        for line in path.read_text().splitlines():
            event = json.loads(line)
            payload = event.get('payload', {})
            if event.get('type') == 'session_meta':
                versions.append(payload.get('cli_version'))
            if event.get('type') == 'turn_context':
                contexts.append((payload.get('model'), payload.get('effort')))
            if event.get('type') == 'event_msg' and payload.get('type') == 'token_count':
                quota = payload.get('rate_limits')
    if not versions or set(versions) != {'0.163.0'}:
        raise RuntimeError(f'Unverified Codex version: {versions}')
    if not contexts or set(contexts) != {(MODEL, 'medium')}:
        raise RuntimeError(f'Unverified actual model/effort: {contexts}')
    if update_quota:
        # Persist non-secret capacity evidence; opaque credit units are not USD.
        write(OUTPUT/'latest-quota.json', quota or {})


def check_quota():
    if (OUTPUT/'STOP').exists():
        raise RuntimeError('STOP marker present; no further model trials will launch')
    frozen_code = OUTPUT/'execution-code.json'
    if frozen_code.exists():
        for relative, expected in json.loads(frozen_code.read_text()).items():
            if hashlib.sha256((ROOT/relative).read_bytes()).hexdigest() != expected:
                raise RuntimeError(f'Execution code changed during frozen experiment: {relative}')
    path = OUTPUT/'latest-quota.json'
    if not path.exists():
        raise RuntimeError('No observed subscription quota; inspect the connectivity probe first')
    quota = json.loads(path.read_text())
    if not isinstance(quota, dict):
        raise RuntimeError('Invalid subscription quota')
    observed = False
    for window in ('primary', 'secondary'):
        value = quota.get(window)
        if value is None:
            continue
        used = value.get('used_percent') if isinstance(value, dict) else None
        if type(used) not in (int, float) or not math.isfinite(used) or not 0 <= used <= 100:
            raise RuntimeError(f'Invalid subscription usage for {window}')
        observed = True
        if used >= 90:
            raise RuntimeError('Subscription usage reached 90%; pause before another trial')
    if not observed:
        raise RuntimeError('No observed subscription usage')
    if quota.get('spend_control_reached') or quota.get('rate_limit_reached_type'):
        raise RuntimeError('Provider reports a usage limit; pause before another trial')


def verify_manifest():
    manifest = json.loads((OUTPUT/'manifest.json').read_text())
    if {row['task_id'] for row in manifest['tasks']} != set(tasks()):
        raise RuntimeError('Task IDs changed after preparation')
    if text(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}']) != manifest['image_id']:
        raise RuntimeError('Frozen runtime image changed')
    for row in manifest['tasks']:
        folder = DATASET/row['task_id']
        actual_files = {str(p.relative_to(folder)) for p in folder.rglob('*') if p.is_file()}
        if actual_files != set(row['files_sha256']):
            raise RuntimeError(f'Frozen task file set changed: {row["task_id"]}')
        for relative, expected in row['files_sha256'].items():
            if hashlib.sha256((DATASET/row['task_id']/relative).read_bytes()).hexdigest() != expected:
                raise RuntimeError(f'Frozen task input changed: {row["task_id"]}/{relative}')


def audit_pair(task_id, phase):
    folder = OUTPUT/phase
    original_trace = folder/'original'/task_id/'session.jsonl'
    harbor_traces = list((folder/'harbor'/task_id).glob('*/agent/sessions/**/*.jsonl'))
    if len(harbor_traces) != 1:
        raise RuntimeError('Expected one fresh Harbor session; inspect additional sessions')

    def signature(path):
        base, prompt, context = None, [], None
        for line in path.read_text().splitlines():
            event = json.loads(line)
            value = event.get('payload', {})
            if event.get('type') == 'session_meta':
                base = (value.get('base_instructions') or {}).get('text')
            if event.get('type') == 'turn_context':
                current = {k: value.get(k) for k in
                           ('model', 'effort', 'cwd', 'approval_policy', 'sandbox_policy')}
                if any(v is None for v in current.values()) or (context is not None and current != context):
                    raise RuntimeError(f'Missing or changed frozen context: {path}')
                context = current
            if event.get('type') == 'response_item' and value.get('role') == 'user':
                text_value = ''.join(c.get('text', '') for c in value.get('content', []))
                if not text_value.startswith('<environment_context>'):
                    prompt.append(text_value)
        return {'base': base, 'prompt': prompt, 'context': context}

    a, b = signature(original_trace), signature(harbor_traces[0])
    expected = (DATASET/task_id/'instruction.md').read_text()
    if not a['context'] or a != b or a['prompt'] != [expected] or not a['base']:
        raise RuntimeError(f'Actual paired prompt/context mismatch: {task_id}')
    pinned = OUTPUT/'base-instructions.txt'
    # Codex's custom-file loader removes the terminal newline. Historical
    # model-supplied text retains it. Pair equality above remains byte-exact.
    if pinned.exists() and a['base'] not in (pinned.read_text(), pinned.read_text().removesuffix('\n')):
        raise RuntimeError(f'Actual base instructions differ from frozen text: {task_id}')
    report = {'task_id': task_id, 'matched': True,
              'signature_sha256': hashlib.sha256(json.dumps(a, sort_keys=True).encode()).hexdigest(),
              'context': a['context']}
    write(folder/'alignment'/f'{task_id}.json', report)
    return report


def prepare():
    if any((OUTPUT/phase).exists() for phase in ('oracle', 'sanity', 'round-1', 'round-2', 'round-3')):
        raise RuntimeError('Cannot regenerate inputs after attempts have started')
    sys.path.insert(0, str(ADAPTER / 'src'))
    from de_bench_upgrade.adapter import DeBenchUpgradeAdapter
    adapter = DeBenchUpgradeAdapter(UPSTREAM, DATASET, overwrite=True)
    selected = adapter.run()
    corpus = tasks()
    assert len(selected) == 62 and set(selected) == set(corpus)
    from de_bench.agents.codex import build_argv
    manifest = []
    for task_id in sorted(selected):
        task = corpus[task_id]
        folder = DATASET / task_id
        expected = build_argv(task.prompt, adapter.api.system_prompt(task), MODEL, 'medium')[-1]
        assert (folder / 'instruction.md').read_text() == expected
        # Same frozen runtime and Codex binary on both sides. No answers in image.
        (folder / 'environment/Dockerfile').write_text(
            f'FROM {IMAGE}\nCOPY workspace/ /work/\n'
            'COPY bootstrap.py add-excludes.json /tmp/\n'
            'RUN python /tmp/bootstrap.py && rm /tmp/bootstrap.py\n')
        config = (folder / 'task.toml').read_text()
        config = config.replace('cpus = 1', 'cpus = 2').replace('memory_mb = 2048', 'memory_mb = 4096')
        (folder / 'task.toml').write_text(config)
        hashes = {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in sorted(folder.rglob('*')) if p.is_file()}
        manifest.append({'task_id': task_id, 'harbor_name': 'astronomer/' + task_id,
                         'timeout_sec': task.max_wall_seconds, 'files_sha256': hashes})
    write(OUTPUT / 'manifest.json', {
        'upstream_revision': text(['git', '-C', UPSTREAM, 'rev-parse', 'HEAD']),
        'adapter_base_revision': text(['git', '-C', ROOT, 'rev-parse', 'HEAD']),
        'harbor_revision': text(['git', '-C', ROOT/'tmp/de-bench-parity/harbor-source', 'rev-parse', 'HEAD']),
        'model': MODEL, 'effort': 'medium', 'codex_version': '0.163.0',
        'image': IMAGE, 'image_id': text(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}']),
        'scope': 'full corpus, both sides local Docker with symmetric locked runtime',
        'resources': {'cpus': 2, 'memory_mb': 4096, 'model_concurrency': 1},
        'sanity_ids': SANITY, 'tasks': manifest,
    })
    patch = subprocess.check_output(['git', '-C', str(ROOT), 'diff', '--', 'src/de-bench-upgrade'])
    (OUTPUT/'preflight').mkdir(exist_ok=True)
    (OUTPUT/'preflight/adapter-working-tree.patch').write_bytes(patch)
    print('Prepared and hash-recorded all 62 tasks', flush=True)


def original(task, phase):
    check_quota()
    from de_bench.tasks import workspace_tar, oracle_tar, system_prompt
    dest = OUTPUT / phase / 'original' / task.id
    if dest.exists():
        raise FileExistsError(f'Attempt already exists: {dest}; inspect before any retry')
    dest.mkdir(parents=True)
    repetition = int(phase.rsplit('-', 1)[1]) - 1 if phase.startswith('round-') else 0
    spec = {'agent': 'codex', 'task_id': task.id, 'config': phase, 'trial': repetition,
            'prompt': task.prompt, 'system_prompt': system_prompt(task),
            'model': MODEL, 'thinking': 'medium', 'max_wall_seconds': task.max_wall_seconds,
            'workspace_tar': base64.b64encode(workspace_tar(task)).decode(), 'live_env': False}
    write(dest/'spec.json', spec)
    auth = Path(os.environ.get('CODEX_HOME', str(Path.home()/'.codex')))/'auth.json'
    pinned = OUTPUT/'base-instructions.txt'
    mount = ['--mount', f'type=bind,source={pinned},target={REMOTE_INSTRUCTIONS},readonly'] if pinned.exists() else []
    cid = text(['docker', 'run', '-d', '--cpus', '2', '--memory', '4g', *mount, IMAGE, 'sleep', 'infinity'])
    try:
        run(['docker', 'exec', cid, 'mkdir', '-p', '/installed-agent/codex-home', '/upstream/src'])
        run(['docker', 'cp', auth, f'{cid}:/installed-agent/codex-home/auth.json'], capture_output=True)
        run(['docker', 'cp', UPSTREAM/'src/de_bench', f'{cid}:/upstream/src/de_bench'], capture_output=True)
        run(['docker', 'cp', ADAPTER/'scripts/parity_original_container.py', f'{cid}:/runner.py'], capture_output=True)
        run(['docker', 'cp', dest/'spec.json', f'{cid}:/input.json'], capture_output=True)
        with (dest/'runner.log').open('w') as log:
            run(['docker', 'exec', cid, 'python', '-I', '/runner.py', 'agent'], stdout=log, stderr=subprocess.STDOUT,
                timeout=task.max_wall_seconds + 180)
        run(['docker', 'cp', f'{cid}:/out/.', dest], capture_output=True)
    finally:
        run(['docker', 'rm', '-f', cid], capture_output=True)
    result = json.loads((dest/'result.json').read_text())
    validate_sessions([dest/'session.jsonl'])
    if result['status'] not in ('completed', 'wall_cap'):
        raise RuntimeError(f'Original agent infrastructure failure: {dest}')
    score_spec = {'config': phase, 'task_id': task.id, 'trial': repetition,
                  'workspace_tar': spec['workspace_tar'],
                  'oracle_tar': base64.b64encode(oracle_tar(task)).decode(),
                  'patch': base64.b64encode((dest/'changes.patch').read_bytes()).decode(),
                  'checks': list(task.checks), 'do_not_modify': list(task.do_not_modify),
                  'replay_dags': list(task.replay_dags or ()), 'live_env': False}
    write(dest/'score-input.json', score_spec)
    cid = text(['docker', 'run', '-d', '--network', 'none', '--cpus', '2', '--memory', '4g', IMAGE, 'sleep', 'infinity'])
    try:
        run(['docker', 'exec', cid, 'mkdir', '-p', '/upstream/src'])
        run(['docker', 'cp', UPSTREAM/'src/de_bench', f'{cid}:/upstream/src/de_bench'], capture_output=True)
        run(['docker', 'cp', ADAPTER/'scripts/parity_original_container.py', f'{cid}:/runner.py'], capture_output=True)
        run(['docker', 'cp', dest/'score-input.json', f'{cid}:/input.json'], capture_output=True)
        with (dest/'scorer.log').open('w') as log:
            run(['docker', 'exec', cid, 'python', '-I', '/runner.py', 'score'], stdout=log, stderr=subprocess.STDOUT, timeout=180)
        run(['docker', 'cp', f'{cid}:/out/result.json', dest/'score.json'], capture_output=True)
    finally:
        run(['docker', 'rm', '-f', cid], capture_output=True)
    score = json.loads((dest/'score.json').read_text())
    if score.get('score_outcome') != 'scored':
        raise RuntimeError(f'Original scoring infrastructure failure: {dest}')
    return score['pass']


def harbor(ids, phase, oracle=False):
    if not oracle:
        check_quota()
    dest = OUTPUT / phase / 'harbor'
    dest.mkdir(parents=True, exist_ok=True)
    name = 'oracle' if oracle else ids[0]
    if (dest/name).exists():
        raise FileExistsError(f'Attempt already exists: {dest/name}')
    agent_env = {}
    if not oracle:
        from de_bench.scoring import dags_root
        workspace = DATASET/ids[0]/'environment/workspace'
        relative_dags = Path(dags_root(str(workspace))).relative_to(workspace)
        dags = str(Path('/work')/relative_dags)
        python_path = '/work:' + dags
        if (workspace/'plugins').is_dir():
            python_path += ':/work/plugins'
        # Reproduce upstream _run_trial's extension of the common image env.
        agent_env = {'PYTHONPATH': python_path + ':/work:/work/dags:/work/plugins',
                     'AIRFLOW__CORE__DAGS_FOLDER': dags}
    cfg = {'schema_version': 2, 'job_name': name, 'jobs_dir': str(dest),
           'n_samples': 1, 'n_concurrent_trials': 4 if oracle else 1,
           'retry': {'max_retries': 0}, 'environment': {'type': 'docker', 'delete': True},
           'agents': [{'name': 'oracle'}] if oracle else [{
               'name': 'codex', 'model_name': 'openai/' + MODEL,
               'env': agent_env,
               'kwargs': {'version': '0.163.0', 'skip_install': True, 'reasoning_effort': 'medium', 'config': {}}}],
           'datasets': [{'path': str(DATASET), 'task_names': ids}]}
    config_path = dest / (name + '.json')
    pinned = OUTPUT/'base-instructions.txt'
    if not oracle and pinned.exists():
        cfg['environment']['mounts'] = [{'type': 'bind', 'source': str(pinned),
            'target': REMOTE_INSTRUCTIONS, 'read_only': True}]
        cfg['agents'][0]['kwargs']['config'] = {'model_instructions_file': REMOTE_INSTRUCTIONS}
    write(config_path, cfg)
    env = dict(os.environ)
    env['CODEX_AUTH_JSON_PATH'] = str(Path(os.environ.get('CODEX_HOME', str(Path.home()/'.codex')))/'auth.json')
    env.pop('OPENAI_API_KEY', None)
    env.pop('CODEX_API_KEY', None)
    with (dest/(name + '.log')).open('w') as log:
        run([Path(sys.executable).parent/'harbor', 'run', '-c', config_path],
            env=env, stdout=log, stderr=subprocess.STDOUT)
    results = [json.loads(p.read_text()) for p in (dest/name).glob('*/result.json')]
    if len(results) != len(ids):
        raise RuntimeError(f'Missing Harbor results: {dest/name}')
    rewards = []
    for result in results:
        exception = result.get('exception_info') or {}
        # Preserve genuine agent outcomes at the benchmark's fixed wall/token cap.
        genuine = {'AgentTimeoutError', 'ContextWindowExceededError',
                   'OutputTokenExceededError', 'ContextLengthExceededError',
                   'OutputLengthExceededError', 'AgentSafetyRefusalError'}
        if exception and exception.get('exception_type') not in genuine:
            raise RuntimeError(f'Harbor trial exception: {dest/name}')
        reward = (result.get('verifier_result') or {}).get('rewards', {}).get('reward')
        if reward not in (0, 1):
            raise RuntimeError(f'Missing/nonbinary Harbor reward: {dest/name}')
        rewards.append(reward)
    if not oracle:
        validate_sessions(list((dest/name).glob('*/agent/sessions/**/*.jsonl')))
    return rewards


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['prepare', 'oracle', 'sanity', 'round-1', 'round-2', 'round-3'])
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    if args.phase == 'prepare':
        prepare(); return
    verify_manifest()
    corpus = tasks()
    if args.phase == 'oracle':
        values = harbor(sorted(corpus), 'oracle', oracle=True)
        if sum(values) != 62:
            raise RuntimeError('Harbor full oracle gate failed')
        original_result = OUTPUT/'oracle/original-preflight.json'
        if not original_result.exists():
            run([sys.executable, ADAPTER/'scripts/validate_upstream_container.py',
                 '--upstream-root', UPSTREAM, '--image', IMAGE,
                 '--output', original_result])
        original_rows = json.loads(original_result.read_text())['rows']
        if len(original_rows) != 124 or any(
                r.get('score_outcome') != 'scored' or r['pass'] != (r['config'] == 'oracle')
                for r in original_rows):
            raise RuntimeError('Original full oracle/baseline gate failed')
        write(OUTPUT/'oracle/passed.json', {'harbor_oracle_passed': 62, 'original_states': 124})
        return
    if not (OUTPUT/'oracle/passed.json').exists():
        raise RuntimeError('Full paired oracle gate must pass first')
    previous = {'round-1': 'sanity', 'round-2': 'round-1', 'round-3': 'round-2'}.get(args.phase)
    if previous and not (OUTPUT/previous/'summary.json').exists():
        raise RuntimeError(f'Previous paired phase {previous} must complete first')
    ids = SANITY if args.phase == 'sanity' else sorted(corpus)
    rows = []
    for task_id in ids:
        if args.resume and (OUTPUT/args.phase/'original'/task_id).exists():
            rows.append(completed_pair(task_id, args.phase))
            print(f'{args.phase}: verified existing pair {task_id}', flush=True)
            continue
        print(f'{args.phase}: original {task_id}', flush=True)
        a = original(corpus[task_id], args.phase)
        print(f'{args.phase}: harbor {task_id}', flush=True)
        b = harbor([task_id], args.phase)[0]
        audit_pair(task_id, args.phase)
        rows.append({'task_id': task_id, 'original': int(a), 'harbor': b})
        write(OUTPUT/args.phase/'progress.json', rows)
        print(f'{task_id}: original={int(a)} harbor={b}', flush=True)
    write(OUTPUT/args.phase/'summary.json', {'rows': rows, 'n': len(ids),
          'original_score': sum(r['original'] for r in rows)/len(ids),
          'harbor_score': sum(r['harbor'] for r in rows)/len(ids)})


def completed_pair(task_id, phase):
    """Reuse only a fully scored, aligned pair; partial attempts require review."""
    folder = OUTPUT/phase
    audit_pair(task_id, phase)
    original_dir = folder/'original'/task_id
    result = json.loads((original_dir/'result.json').read_text())
    score = json.loads((original_dir/'score.json').read_text())
    trials = list((folder/'harbor'/task_id).glob('*/result.json'))
    if result['status'] not in ('completed', 'wall_cap') or score.get('score_outcome') != 'scored' or len(trials) != 1:
        raise RuntimeError(f'Incomplete existing pair: {task_id}')
    trial = json.loads(trials[0].read_text())
    reward = (trial.get('verifier_result') or {}).get('rewards', {}).get('reward')
    genuine = {'AgentTimeoutError', 'ContextWindowExceededError', 'OutputTokenExceededError',
               'ContextLengthExceededError', 'OutputLengthExceededError', 'AgentSafetyRefusalError'}
    exc = trial.get('exception_info') or {}
    if score['pass'] not in (0, 1) or reward not in (0, 1) or (exc and exc.get('exception_type') not in genuine):
        raise RuntimeError(f'Invalid existing scores: {task_id}')
    validate_sessions([original_dir/'session.jsonl', *list((trials[0].parent/'agent/sessions').rglob('*.jsonl'))], update_quota=False)
    return {'task_id': task_id, 'original': int(score['pass']), 'harbor': reward}


if __name__ == '__main__':
    phase = sys.argv[1] if len(sys.argv) > 1 else ''
    tracked = phase in {'oracle', 'sanity', 'round-1', 'round-2', 'round-3'}
    state = OUTPUT/phase/'controller-status.json' if tracked else None
    if state:
        write(state, {'phase': phase, 'status': 'running', 'pid': os.getpid(), 'started_at_unix': time.time()})
    try:
        main()
    except BaseException as error:
        if state:
            write(state, {'phase': phase, 'status': 'stopped', 'pid': os.getpid(),
                          'reason': str(error), 'finished_at_unix': time.time()})
        raise
    else:
        if state:
            write(state, {'phase': phase, 'status': 'complete', 'pid': os.getpid(), 'finished_at_unix': time.time()})
