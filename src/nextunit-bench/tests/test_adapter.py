"""Checks of the generated task set (run: uv run --with pytest --with numpy --with pandas pytest tests/ -q, with
NEXTUNIT_REPO pointing to a NextUnit-Bench checkout at v1.0, or without it to clone one)."""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from nextunit_bench.adapter import (AGENT_ALLOWED_HOSTS, BLOCKED_DATASETS, MANIFEST_SHA256, NEXTUNIT_COMMIT,  # noqa: E402
                                    NextUnitBenchAdapter, ensure_repo)
from nextunit_bench.main import main  # noqa: E402

REPO = ensure_repo(Path(os.environ['NEXTUNIT_REPO']) if os.environ.get('NEXTUNIT_REPO') else None,
                   Path(tempfile.gettempdir()) / 'nextunit-bench-adapter')


@pytest.fixture(scope='module')
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp('datasets')
    main(['--output-dir', str(out), '--nextunit-repo', str(REPO)])
    return out


def test_one_task_per_fold(generated):
    with open(REPO / 'nextunit/benchmark/baseline_B.csv', newline='') as handle:
        folds = {(r['dataset'], int(r['fold'])) for r in csv.DictReader(handle)}
    tasks = sorted(p for p in generated.iterdir() if p.is_dir())
    blocked = {f for f in folds if f[0] in BLOCKED_DATASETS}
    assert len(folds) == 58 and len(blocked) == 6 and len(tasks) == 52
    names = set()
    for task in tasks:
        config = tomllib.loads((task / 'task.toml').read_text())
        meta = config['metadata']
        assert (meta['nextunit_dataset'], meta['nextunit_fold']) in folds
        assert config['task']['name'] == f'nextunit-bench/{task.name}'
        assert re.fullmatch(r'nextunit-bench/[a-z0-9-]+-fold-[1-4]', config['task']['name'])
        names.add(config['task']['name'])
    assert len(names) == 52


def test_files_and_placeholders(generated):
    for task in generated.iterdir():
        for relative in ('task.toml', 'instruction.md', 'environment/Dockerfile', 'tests/Dockerfile', 'tests/test.sh',
                         'solution/solve.sh', 'environment/runtime.lock', 'tests/runtime.lock',
                         'environment/tools/compute_mcp_local.py', 'environment/tools/relink_workspace.py',
                         'environment/tools/strip_docstring.py',
                         'tests/evaluate_submission.py', 'solution/constant_artifact.py'):
            text = (task / relative).read_text()
            assert '{{' not in text, (task.name, relative)
        assert os.access(task / 'tests/test.sh', os.X_OK) and os.access(task / 'solution/solve.sh', os.X_OK)


def test_prompt_is_the_papers(generated):
    prompt = (REPO / 'nextunit/benchmark/prompts/initial_prompt.txt').read_text(encoding='utf-8')
    assert all((t / 'instruction.md').read_text(encoding='utf-8') == prompt for t in generated.iterdir())


def test_pins(generated):
    dockerfile = (generated / 'cmapss-fold-1' / 'environment' / 'Dockerfile').read_text()
    assert NEXTUNIT_COMMIT in dockerfile and MANIFEST_SHA256 in dockerfile
    assert (generated / 'cmapss-fold-1' / 'environment' / 'Dockerfile').read_text().count('FROM ') == 6


def test_cpu_lock_keeps_every_version():
    upstream = (REPO / 'runtime/requirements.lock').read_text().splitlines()
    cpu = NextUnitBenchAdapter(REPO, Path('.')).runtime_lock().splitlines()
    pins = lambda lines: {l.split('==')[0]: l.split('==')[1].split('+')[0] for l in lines if '==' in l}
    up, down = pins(upstream), pins(cpu)
    dropped = set(up) - set(down)
    assert all(re.match(r'nvidia-|cuda-|triton$', name) for name in dropped), dropped
    assert all(down[name] == up[name] for name in down)
    assert down['torch'] == '2.11.0' and 'torch==2.11.0+cpu' in cpu and 'cu126' not in '\n'.join(cpu)
    uncommented = lambda lines: [l for l in lines if not l.startswith('#')]
    cuda = NextUnitBenchAdapter(REPO, Path('.'), runtime_variant='cuda').runtime_lock().splitlines()
    assert cuda == uncommented(upstream)


def test_parity_split(tmp_path):
    main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--split', 'parity'])
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == [
        'calce-fold-1', 'cmapss-fold-1', 'cwru-fold-1', 'nb1-fold-1', 'phme20-fold-1']


def test_task_ids_and_limit(tmp_path):
    main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'nextunit-bench/cwru-fold-2',
          'xjtu-sy-fold-3', 'mimii-due-fold-1'])
    assert sorted(p.name for p in tmp_path.iterdir()) == ['cwru-fold-2', 'mimii-due-fold-1', 'xjtu-sy-fold-3']
    with pytest.raises(SystemExit):
        main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'cwru-fold-9'])
    with pytest.raises(SystemExit, match='include-blocked'):
        main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'cfrp-fold-1'])
    main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'cfrp-fold-1', '--include-blocked'])
    assert (tmp_path / 'cfrp-fold-1' / 'task.toml').exists()


def test_existing_tasks_are_reported_as_kept(tmp_path, capsys):
    arguments = ['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'nb1-fold-1']
    main(arguments)
    assert '1 task(s) written, 0 kept' in capsys.readouterr().out
    main(arguments)
    assert '0 task(s) written, 1 kept' in capsys.readouterr().out
    main(arguments + ['--overwrite'])
    assert '1 task(s) written, 0 kept' in capsys.readouterr().out


def test_repository_must_be_a_git_checkout(tmp_path):
    (tmp_path / 'nextunit' / 'benchmark').mkdir(parents=True)
    with pytest.raises(SystemExit, match='not a git checkout'):
        ensure_repo(tmp_path, tmp_path / 'cache')


def test_constant_rule_matches_metric():
    adapter = NextUnitBenchAdapter(REPO, Path('.'))
    for directory in (REPO / 'nextunit/benchmark/tasks').iterdir():
        metric = json.loads((directory / 'task.json').read_text())['metric']
        expected = {'accuracy': 'mode', 'balanced_accuracy': 'mode', 'mae': 'median', 'rmse': 'median'}.get(metric, 'zero')
        assert adapter.constant_rule(directory.name) == expected


def test_harbor_config_semantics(generated):
    config = tomllib.loads((generated / 'nb1-fold-2' / 'task.toml').read_text())
    assert config['agent'] == {'timeout_sec': 7200.0, 'network_mode': 'allowlist',
                               'allowed_hosts': list(AGENT_ALLOWED_HOSTS)}
    assert config['verifier']['environment_mode'] == 'separate' and config['verifier']['network_mode'] == 'no-network'
    assert config['verifier']['environment']['network_mode'] == 'no-network'
    assert config['environment']['cpus'] == 4 and config['environment']['memory_mb'] == 10240
    assert config['verifier']['environment']['memory_mb'] == 10240
    assert config['environment']['mcp_servers'][0]['name'] == 'compute'
    assert config['artifacts'][0]['exclude'] == ['./development', './task.md', './info.md']
    assert config['verifier']['collect'][0]['command'].endswith('relink_workspace.py')


def test_public_agent_network_option(tmp_path):
    main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'nb1-fold-2',
          '--agent-network', 'public'])
    config = tomllib.loads((tmp_path / 'nb1-fold-2' / 'task.toml').read_text())
    assert config['agent'] == {'timeout_sec': 7200.0, 'network_mode': 'public'}


def test_verifier_user_has_no_home_and_files_are_swept(generated):
    dockerfile = (generated / 'nb1-fold-2' / 'tests' / 'Dockerfile').read_text()
    assert '--no-create-home' in dockerfile and '--create-home ' not in dockerfile
    evaluator = (generated / 'nb1-fold-2' / 'tests' / 'evaluate_submission.py').read_text()
    assert 'lock_down(' in evaluator and "'/workspace'" in evaluator and "'/logs'" in evaluator


def _results_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location('nextunit_results', Path(__file__).resolve().parents[1] / 'scripts' / 'nextunit_results.py')
    results = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(results)
    return results


def _job(tmp_path, planned, trials):
    """A Harbor job directory: lock.json plans ``planned`` task names; each trial is (directory, task, started_at,
    exception, metrics or None)."""
    job = tmp_path / 'job'
    job.mkdir(parents=True)
    (job / 'lock.json').write_text(json.dumps({'trials': [{'task': {'name': name}} for name in planned]}))
    (job / 'config.json').write_text('{}')
    (job / 'result.json').write_text('{}')
    for directory, task, started, exception, metrics in trials:
        trial = job / directory
        (trial / 'verifier').mkdir(parents=True)
        (trial / 'config.json').write_text('{}')
        (trial / 'result.json').write_text(json.dumps({
            'task_name': f'nextunit-bench/{task}', 'started_at': started,
            'exception_info': {'exception_type': exception} if exception else None}))
        if metrics is not None:
            (trial / 'verifier' / 'metrics.json').write_text(json.dumps(metrics))
    return job


def _check_oracle(job, *extra):
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = _results_module().main(['check-oracle', str(job), '--nextunit-repo', str(REPO), *extra])
    return code, json.loads(out.getvalue())


def _ahu(fold, E, S=0.0):
    return {'dataset': 'AHU21', 'fold': fold, 'status': 'completed', 'E': E, 'S': S}


def test_check_oracle_fails_on_a_verifier_error_record(tmp_path):
    """Review case 1: fold 2's verifier wrote its error record (no S); the job must not pass on fold 1 alone."""
    error = {'dataset': 'AHU21', 'fold': 2, 'error': 'OSError: boom', 'traceback': '...'}
    job = _job(tmp_path, ['ahu21-fold-1', 'ahu21-fold-2'],
               [('a', 'ahu21-fold-1', '2026-12-18T00:00:00Z', None, _ahu(1, 0.5)),
                ('b', 'ahu21-fold-2', '2026-12-18T00:00:00Z', 'RewardFileNotFoundError', error)])
    code, report = _check_oracle(job)
    assert code == 1 and report['all_match'] is False and report['requested_folds'] == 2
    assert report['matching'] == 1 and report['unresolved'] == 1
    good = _job(tmp_path / 'ok', ['ahu21-fold-1', 'ahu21-fold-2'],
                [('a', 'ahu21-fold-1', '2026-12-18T00:00:00Z', None, _ahu(1, 0.5)),
                 ('b', 'ahu21-fold-2', '2026-12-18T00:00:00Z', None, _ahu(2, 0.5))])
    assert _check_oracle(good)[0] == 0


def test_check_oracle_fails_on_missing_folds_and_crashed_verifiers(tmp_path):
    job = _job(tmp_path, ['ahu21-fold-1', 'ahu21-fold-2', 'ahu21-fold-3'],
               [('a', 'ahu21-fold-1', '2026-12-18T00:00:00Z', None, _ahu(1, 0.5)),
                ('b', 'ahu21-fold-2', '2026-12-18T00:00:00Z', 'VerifierTimeoutError', None)])
    code, report = _check_oracle(job)
    assert code == 1 and report['unresolved'] == 2
    assert {r['fold']: r['problem'] for r in report['rows']}[3] == 'no trial'
    code, report = _check_oracle(job, '--folds', 'AHU21:1')       # an explicit fold list overrides lock.json
    assert code == 0 and report['all_match'] is True and report['requested_folds'] == 1


def test_duplicate_attempts_need_an_explicit_choice(tmp_path):
    """Review case 2: a second attempt of fold 1 (E = 0.6); renaming its directory must not change the outcome."""
    results = []
    for name in ('z', '0'):
        job = _job(tmp_path / name, ['ahu21-fold-1', 'ahu21-fold-2'],
                   [('ahu21-fold-1__first', 'ahu21-fold-1', '2026-12-18T00:00:00Z', None, _ahu(1, 0.5)),
                    (name, 'ahu21-fold-1', '2026-12-18T01:00:00Z', None, _ahu(1, 0.6)),
                    ('ahu21-fold-2__x', 'ahu21-fold-2', '2026-12-18T00:00:00Z', None, _ahu(2, 0.5))])
        results.append({policy: _check_oracle(job, '--attempt', policy)[0] for policy in ('error', 'first', 'latest')})
    assert results[0] == results[1] == {'error': 1, 'first': 0, 'latest': 1}


def test_rerun_policy_drops_infrastructure_failures(tmp_path):
    job = _job(tmp_path, ['ahu21-fold-1'],
               [('a', 'ahu21-fold-1', '2026-12-18T00:00:00Z', 'NonZeroAgentExitCodeError', _ahu(1, 0.9)),
                ('b', 'ahu21-fold-1', '2026-12-18T01:00:00Z', None, _ahu(1, 0.5))])
    assert _check_oracle(job)[0] == 1
    assert _check_oracle(job, '--attempt', 'rerun')[0] == 0


def test_results_script_counts_agent_timeouts_as_failed(tmp_path):
    results = _results_module()
    nb1 = lambda fold: {'dataset': 'NB1', 'fold': fold, 'status': 'completed', 'E': 0.3, 'S': 20.0}
    job = _job(tmp_path, ['nb1-fold-1', 'nb1-fold-2'],
               [('a', 'nb1-fold-1', '2026-12-18T00:00:00Z', 'AgentTimeoutError', nb1(1)),
                ('b', 'nb1-fold-2', '2026-12-18T00:00:00Z', None, nb1(2))])
    known = {'nb1-fold-1': ('NB1', 1), 'nb1-fold-2': ('NB1', 2)}
    requested = set(known.values())
    records, problems = results.collect(job, requested, known)
    assert not problems
    assert records[('NB1', 1)]['status'] == 'failed' and records[('NB1', 1)]['E'] is None
    assert records[('NB1', 1)]['failure_category'] == 'DEVELOPMENT_WALL_TIMEOUT'
    assert records[('NB1', 2)]['status'] == 'completed' and records[('NB1', 2)]['E'] == 0.3
    assert results.mean_fold_s(records, requested) == 10.0
    assert results.collect(job, requested, known, upstream_timeouts=False)[0][('NB1', 1)]['E'] == 0.3


def _run_verifier(tmp_path, monkeypatch, workspace):
    """Run the verifier script's main() on the host for CMAPSS fold 1, with /logs/verifier redirected."""
    pytest.importorskip('numpy')
    pytest.importorskip('pandas')
    monkeypatch.syspath_prepend(str(REPO))
    evaluator = _load(Path(__file__).resolve().parents[1] / 'src/nextunit_bench/task-template/tests/evaluate_submission.py',
                      'evaluate_submission')
    monkeypatch.setattr(evaluator, 'LOGS', tmp_path / 'logs')
    monkeypatch.setattr(sys, 'argv', ['evaluate_submission.py', '--dataset', 'CMAPSS', '--fold', '1',
                                      '--workspace', str(workspace), '--work', str(tmp_path / 'work')])
    code = evaluator.main()
    reward = tmp_path / 'logs' / 'reward.json'
    return code, json.loads((tmp_path / 'logs' / 'metrics.json').read_text()), (json.loads(reward.read_text()) if reward.exists() else None)


def test_missing_workspace_is_an_infrastructure_error(tmp_path, monkeypatch, capsys):
    """A failed artifact hand-off (no /workspace in the verifier) fails the verifier without a reward."""
    code, metrics, reward = _run_verifier(tmp_path, monkeypatch, tmp_path / 'workspace')
    assert code == 2 and reward is None and 'S' not in metrics
    assert metrics['error'].startswith('HandOffError: no workspace was collected')


def test_empty_workspace_is_a_validation_error_scored_zero(tmp_path, monkeypatch, capsys):
    """What the nop agent leaves: an empty but present workspace is the agent's failure (S = 0), not an error."""
    (tmp_path / 'workspace').mkdir()
    code, metrics, reward = _run_verifier(tmp_path, monkeypatch, tmp_path / 'workspace')
    assert code == 0 and reward == {'reward': 0.0}
    assert metrics['failure_category'] == 'NO_VALID_SUBMISSION' and metrics['S'] == 0.0
    assert metrics['error'].startswith('ArtifactError') and 'artifact.py' in metrics['error']


def test_agent_visible_files_do_not_name_the_benchmark(generated):
    """Files copied into the agent's image (besides the benchmark's own task.md, info.md and data) carry no name,
    path or link that identifies the benchmark."""
    for task in generated.iterdir():
        dockerfile = (task / 'environment' / 'Dockerfile').read_text()
        agent_stage = dockerfile[dockerfile.index('FROM runtime AS agent'):]
        destinations = [line.split()[-1] for line in agent_stage.splitlines() if line.startswith('COPY')]
        assert destinations == ['/workspace/', '/opt/compute-tools/compute_mcp.py', '/opt/compute-tools/']
        assert 'strip_docstring.py /opt/compute-tools/compute_mcp.py' in agent_stage
        assert not any(w in (task / 'environment' / 'runtime.lock').read_text().lower() for w in ('nextunit', 'harbor'))
        for path in (task / 'environment' / 'tools').iterdir():
            text = path.read_text().lower()
            assert not any(word in text for word in ('nextunit', 'next-unit', 'harbor', 'benchmark', 'github')), path
        config = tomllib.loads((task / 'task.toml').read_text())
        assert all('nextunit' not in arg for arg in config['environment']['mcp_servers'][0]['args'])


def test_upstream_compute_server_after_build_step(tmp_path):
    """The upstream compute_mcp.py, as the agent image holds it: module docstring removed, tools unchanged, and no
    word that names the evaluation setting."""
    import subprocess
    tools = Path(__file__).resolve().parents[1] / 'src/nextunit_bench/task-template/environment/tools'
    upstream = REPO / 'nextunit/runner/compute_mcp.py'
    copy = tmp_path / 'compute_mcp.py'
    copy.write_text(upstream.read_text(encoding='utf-8'), encoding='utf-8')
    subprocess.run([sys.executable, str(tools / 'strip_docstring.py'), str(copy)], check=True)
    text = copy.read_text(encoding='utf-8')
    assert not any(w in text.lower() for w in ('nextunit', 'benchmark', 'harbor', 'github', 'under test', 'paper'))
    assert _load(copy, 'stripped').tools_for_mode('B') == _load(upstream, 'original').tools_for_mode('B')
    assert text.splitlines() == upstream.read_text(encoding='utf-8').splitlines()[4:]


def _load(path, name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _runner_out(tmp_path, results):
    """An original-runner output directory: ``results`` maps (dataset, fold, label) to result.json contents."""
    out = tmp_path / 'runs'
    for (dataset, fold, label), result in results.items():
        trajectory = out / 'trajectories' / f'{dataset}_f{fold}_{label}_r1'
        trajectory.mkdir(parents=True)
        (trajectory / 'result.json').write_text(json.dumps(result))
    return out


def _score_runner(out, *extra):
    import contextlib
    import io
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = _results_module().main(['score-runner', str(out), '--nextunit-repo', str(REPO), *extra])
    return code, json.loads(stdout.getvalue()), stderr.getvalue()


@pytest.mark.parametrize('bad', ['missing', None, float('nan'), float('inf'), '12.5', True])
def test_score_runner_rejects_a_completed_fold_without_a_finite_score(tmp_path, bad):
    good = {'status': 'completed', 'E': 1.0, 'S': 40.0}
    broken = {'status': 'completed', 'E': 1.0}
    if bad != 'missing':
        broken['S'] = bad
    out = _runner_out(tmp_path, {('AHU21', 1, 'r1'): good, ('AHU21', 2, 'r1'): broken})
    code, summary, stderr = _score_runner(out, '--folds', 'AHU21:1', 'AHU21:2', '--label', 'r1')
    assert code == 1 and summary['scored_folds'] == 1 and summary['mean_fold_S'] is None
    assert 'AHU21 fold 2' in stderr and 'non-finite S' in stderr


def test_score_runner_keeps_a_genuine_zero_and_scores_failed_folds_zero(tmp_path):
    out = _runner_out(tmp_path, {
        ('AHU21', 1, 'r1'): {'status': 'completed', 'E': 1.0, 'S': 60.0},
        ('AHU21', 2, 'r1'): {'status': 'completed', 'E': 9.0, 'S': 0.0},
        ('AHU21', 3, 'r1'): {'status': 'failed', 'failure_category': 'NO_VALID_SUBMISSION'},
    })
    code, summary, _ = _score_runner(out, '--folds', 'AHU21:1', 'AHU21:2', 'AHU21:3', '--label', 'r1')
    assert code == 0 and summary['scored_folds'] == 3 and summary['mean_fold_S'] == pytest.approx(20.0)


def test_score_runner_per_dataset_labels(tmp_path):
    out = _runner_out(tmp_path, {
        ('AHU21', 1, 'pilot'): {'status': 'completed', 'E': 1.0, 'S': 30.0},
        ('AHU21', 2, 'r1'): {'status': 'completed', 'E': 1.0, 'S': 50.0},
    })
    code, summary, _ = _score_runner(out, '--folds', 'AHU21:1', 'AHU21:2', '--label', 'r1', '--label', 'AHU21=pilot')
    assert code == 1  # AHU21 fold 2 is looked up under 'pilot' too
    code, summary, _ = _score_runner(out, '--folds', 'AHU21:1', '--label', 'r1', '--label', 'AHU21=pilot')
    assert code == 0 and summary['mean_fold_S'] == pytest.approx(30.0)


@pytest.mark.parametrize('status, kind', [('failed', 'infrastructure'), ('skipped', 'infrastructure'),
                                          ('ok', 'scored'), ('empty', 'scored'), (None, 'scored')])
def test_a_failed_workspace_download_is_an_infrastructure_failure(tmp_path, status, kind):
    """Re-review: Harbor keeps the empty host directory when the /workspace download fails, so the verifier scores
    NO_VALID_SUBMISSION; the trial's artifacts/manifest.json is what marks it as a failed hand-off."""
    results = _results_module()
    empty = {'dataset': 'NB1', 'fold': 1, 'status': 'failed', 'E': None, 'S': 0.0,
             'failure_category': 'NO_VALID_SUBMISSION'}
    job = _job(tmp_path, ['nb1-fold-1'], [('a', 'nb1-fold-1', '2026-12-18T00:00:00Z', None, empty)])
    if status is not None:
        (job / 'a' / 'artifacts').mkdir()
        (job / 'a' / 'artifacts' / 'manifest.json').write_text(json.dumps([
            {'source': '/logs/artifacts', 'destination': 'artifacts/logs/artifacts', 'type': 'directory', 'status': 'ok'},
            {'source': '/workspace', 'destination': 'artifacts/workspace', 'type': 'directory', 'status': status}]))
    known = {'nb1-fold-1': ('NB1', 1)}
    assert results.classify(job / 'a', known, True)['kind'] == kind
    records, problems = results.collect(job, set(known.values()), known)
    assert (('NB1', 1) in problems) == (kind == 'infrastructure')
