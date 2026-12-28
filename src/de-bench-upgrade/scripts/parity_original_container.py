"""Execute pinned upstream function bodies in a disposable local Docker container.

The host supplies only the task workspace and prompts for agent execution. Oracle
and grading inputs are supplied exclusively to a separate, networkless scorer.
Provider setup and Codex version are explicit experiment adaptations.
"""
import ast
import base64
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import sys


def main():
    mode = sys.argv[1]
    spec_path = Path('/input.json')
    spec = json.loads(spec_path.read_text())
    for key in ('workspace_tar', 'oracle_tar', 'patch'):
        if key in spec:
            spec[key] = base64.b64decode(spec[key], validate=True)
    source = Path('/upstream/src/de_bench/modal_app.py')
    tree = ast.parse(source.read_text())
    names = {'_prepare_workspace_extras', '_pin_warehouse_clock',
             '_preflight', '_run_trial', '_score_trial'}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    if len(nodes) != len(names):
        raise ValueError('Pinned upstream function set changed')
    for node in nodes:
        node.decorator_list = []  # Modal transport only; function bodies stay intact.
    ns = {'WORKDIR': '/work', 'EXPECTED_VERSIONS': {'codex': '0.163.0'},
          '_PREFLIGHT_TOOLS': ('af', 'airflow', 'python3', 'git', 'ps', 'uv')}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), ns)
    sys.path.insert(0, '/upstream/src')
    output = Path('/out')
    output.mkdir(exist_ok=True)
    if mode == 'agent':
        from de_bench.agents import AGENTS
        original = AGENTS['codex']
        if spec['model'] != 'gpt-6-astra' or spec['thinking'] != 'medium':
            raise ValueError('Experiment model/effort is frozen')

        def pre_run(env):
            # Use only the supplied subscription authentication, no gateway defaults.
            home = Path(env['CODEX_HOME'])
            home.mkdir(parents=True, exist_ok=True)
            pinned = Path('/parity-base-instructions.txt')
            (home / 'config.toml').write_text(
                'model_instructions_file = "/parity-base-instructions.txt"\n' if pinned.exists() else '')
            # No per-task venv in this static corpus. Both sides retain the
            # identical image/login-shell PATH, rather than changing one side.

        def build_argv(*args):
            argv = original.build_argv(*args)
            # Harbor's standard Codex agent enables this feature explicitly.
            argv[2:2] = ['--enable', 'unified_exec']
            return argv

        AGENTS['codex'] = replace(original, pre_run=pre_run, build_argv=build_argv,
                                  resolve_model=lambda value: value,
                                  session_dir='/installed-agent/codex-home/sessions')
        # No task specification or controller source is exposed to the solving agent.
        spec_path.unlink()
        Path(__file__).unlink()
        result = ns['_run_trial'](spec)
        for name, data in result.pop('artifacts').items():
            (output / name).write_bytes(data)
        sessions = Path('/installed-agent/codex-home/sessions')
        if sessions.exists():
            shutil.copytree(sessions, output/'sessions')
        result['telemetry']['cost_usd'] = None
        result['billing_basis'] = 'ChatGPT subscription; upstream gateway price estimate discarded'
        result['transport'] = 'local Docker; unmodified upstream _run_trial body'
    elif mode == 'score':
        result = ns['_score_trial'](spec)
    else:
        raise ValueError(mode)
    (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
