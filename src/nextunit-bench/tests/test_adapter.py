"""Checks of the generated task set (run: uv run --with pytest pytest tests/ -q, with NEXTUNIT_REPO pointing to a
NextUnit-Bench checkout at v1.0, or without it to clone one)."""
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
from nextunit_bench.adapter import MANIFEST_SHA256, NEXTUNIT_COMMIT, NextUnitBenchAdapter, ensure_repo  # noqa: E402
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
    assert len(folds) == 58 and len(tasks) == 58
    names = set()
    for task in tasks:
        config = tomllib.loads((task / 'task.toml').read_text())
        meta = config['metadata']
        assert (meta['nextunit_dataset'], meta['nextunit_fold']) in folds
        assert config['task']['name'] == f'nextunit-bench/{task.name}'
        assert re.fullmatch(r'nextunit-bench/[a-z0-9-]+-fold-[1-4]', config['task']['name'])
        names.add(config['task']['name'])
    assert len(names) == 58


def test_files_and_placeholders(generated):
    for task in generated.iterdir():
        for relative in ('task.toml', 'instruction.md', 'environment/Dockerfile', 'tests/Dockerfile', 'tests/test.sh',
                         'solution/solve.sh', 'environment/runtime.lock', 'tests/runtime.lock',
                         'environment/tools/compute_mcp_local.py', 'environment/tools/relink_workspace.py',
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
    assert len([p for p in tmp_path.iterdir() if p.is_dir()]) == 10


def test_task_ids_and_limit(tmp_path):
    main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'nextunit-bench/cwru-fold-2',
          'xjtu-sy-fold-3', 'mimii-due-fold-1'])
    assert sorted(p.name for p in tmp_path.iterdir()) == ['cwru-fold-2', 'mimii-due-fold-1', 'xjtu-sy-fold-3']
    with pytest.raises(SystemExit):
        main(['--output-dir', str(tmp_path), '--nextunit-repo', str(REPO), '--task-ids', 'cwru-fold-9'])


def test_constant_rule_matches_metric():
    adapter = NextUnitBenchAdapter(REPO, Path('.'))
    for directory in (REPO / 'nextunit/benchmark/tasks').iterdir():
        metric = json.loads((directory / 'task.json').read_text())['metric']
        expected = {'accuracy': 'mode', 'balanced_accuracy': 'mode', 'mae': 'median', 'rmse': 'median'}.get(metric, 'zero')
        assert adapter.constant_rule(directory.name) == expected


def test_harbor_config_semantics(generated):
    config = tomllib.loads((generated / 'nb1-fold-2' / 'task.toml').read_text())
    assert config['agent'] == {'timeout_sec': 7200.0, 'network_mode': 'public'}
    assert config['verifier']['environment_mode'] == 'separate' and config['verifier']['network_mode'] == 'no-network'
    assert config['verifier']['environment']['network_mode'] == 'no-network'
    assert config['environment']['cpus'] == 4 and config['environment']['memory_mb'] == 8192
    assert config['environment']['mcp_servers'][0]['name'] == 'compute'
    assert config['artifacts'][0]['exclude'] == ['./development', './task.md', './info.md']
    assert config['verifier']['collect'][0]['command'].endswith('relink_workspace.py')


def test_results_script_counts_agent_timeouts_as_failed(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('nextunit_results', Path(__file__).resolve().parents[1] / 'scripts' / 'nextunit_results.py')
    results = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(results)
    for name, exception in (('a', 'AgentTimeoutError'), ('b', None)):
        trial = tmp_path / name
        (trial / 'verifier').mkdir(parents=True)
        fold = 1 if name == 'a' else 2
        (trial / 'verifier' / 'metrics.json').write_text(json.dumps(
            {'dataset': 'NB1', 'fold': fold, 'status': 'completed', 'E': 0.3, 'S': 20.0}))
        info = {'exception_type': exception} if exception else None
        (trial / 'result.json').write_text(json.dumps({'exception_info': info}))
    records = results.collect(tmp_path)
    assert records[('NB1', 1)]['status'] == 'failed' and records[('NB1', 1)]['E'] is None
    assert records[('NB1', 1)]['failure_category'] == 'DEVELOPMENT_WALL_TIMEOUT'
    assert records[('NB1', 2)]['status'] == 'completed' and records[('NB1', 2)]['E'] == 0.3
    assert results.collect(tmp_path, upstream_timeouts=False)[('NB1', 1)]['E'] == 0.3


def test_agent_visible_files_do_not_name_the_benchmark(generated):
    """Files copied into the agent's image (besides the benchmark's own task.md, info.md and data) carry no name,
    path or link that identifies the benchmark."""
    for task in generated.iterdir():
        dockerfile = (task / 'environment' / 'Dockerfile').read_text()
        agent_stage = dockerfile[dockerfile.index('FROM runtime AS agent'):]
        destinations = [line.split()[-1] for line in agent_stage.splitlines() if line.startswith('COPY')]
        assert destinations == ['/workspace/', '/opt/compute-tools/compute_mcp.py', '/opt/compute-tools/']
        assert not any(w in (task / 'environment' / 'runtime.lock').read_text().lower() for w in ('nextunit', 'harbor'))
        for path in (task / 'environment' / 'tools').iterdir():
            text = path.read_text().lower()
            assert not any(word in text for word in ('nextunit', 'next-unit', 'harbor', 'benchmark', 'github')), path
        config = tomllib.loads((task / 'task.toml').read_text())
        assert all('nextunit' not in arg for arg in config['environment']['mcp_servers'][0]['args'])
