"""Generate Harbor tasks from NextUnit-Bench v1.0: one task per fold (58 tasks over 24 PHM datasets).

Each task has two images built from the same shared stages:

* ``environment/Dockerfile`` (the agent): the predictors' runtime and ``/workspace`` with ``task.md``, ``info.md``
  and the development view of the fold, exactly as the paper's runner staged it. The two compute tools of the paper
  (``run_command``, ``run_light_command``) are served by a stdio MCP server declared in task.toml.
* ``tests/Dockerfile`` (a Harbor separate verifier): the fold's hidden units and labels, the pinned evaluator and the
  same runtime. It seals the agent's ``/workspace`` and runs it on the hidden units offline.

Data are never redistributed: both images download the raw files from the routes the benchmark records, check them
against its SHA-256 lists, run the benchmark's own converters and verify every prepared file before use.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

NEXTUNIT_REPO_URL = 'https://github.com/JialingRichard/nextunit-bench.git'
NEXTUNIT_COMMIT = 'e5693a21b23ce681f3b7d8a32c299d65a5fcaf87'          # tag v1.0 (commit)
MANIFEST_SHA256 = '839412c879fab8bb79ff8ea9743817dbfe256c934d2681eeb8c2cb53ab92f5ca'
ORGANIZATION = 'nextunit-bench'
TEMPLATE = Path(__file__).resolve().parent / 'task-template'
RUNTIME_VARIANTS = ('cpu', 'cuda')
AGENT_NETWORKS = ('allowlist', 'public')
# Hosts the agent may reach during development by default: the Python package indexes (Harbor adds the model
# provider's API host itself). Upstream allows the whole internet; --agent-network public restores that for parity.
AGENT_ALLOWED_HOSTS = ('pypi.org', 'files.pythonhosted.org', 'download.pytorch.org')
# Folds whose data cannot be built at the pinned commit: CFRP's official archive changed after v1.0 and no longer
# matches the recorded SHA-256 (NASA_2_Composites.zip); MATWI's only route (KU Leuven RDR) now redirects to a
# KU Leuven sign-in. Generated only with include_blocked.
BLOCKED_DATASETS = {
    'CFRP': 'upstream NASA_2_Composites.zip no longer matches the size and SHA-256 recorded at v1.0',
    'MATWI': 'its only download route (rdr.kuleuven.be datafiles) now redirects to a KU Leuven sign-in',
}
# Packages of the upstream runtime lock that exist only for CUDA builds of PyTorch.
CUDA_ONLY = re.compile(r'^(nvidia-[a-z0-9-]+|cuda-bindings|cuda-pathfinder|cuda-toolkit|triton)==')
GIB = 2 ** 30


@dataclass(frozen=True)
class Fold:
    dataset: str
    fold: int

    @property
    def local_id(self) -> str:
        return f'{self.dataset.lower().replace("_", "-")}-fold-{self.fold}'

    @property
    def name(self) -> str:
        return f'{ORGANIZATION}/{self.local_id}'


def ensure_repo(path: Path | None, cache: Path) -> Path:
    """The NextUnit-Bench checkout at the pinned commit (cloned into ``cache`` unless ``path`` is given)."""
    if path is not None:
        repo = Path(path).resolve()
    else:
        repo = cache / 'nextunit-bench'
        try:
            if not (repo / '.git').exists():
                cache.mkdir(parents=True, exist_ok=True)
                subprocess.run(['git', 'clone', '--quiet', NEXTUNIT_REPO_URL, str(repo)], check=True)
            subprocess.run(['git', '-C', str(repo), 'checkout', '--quiet', '--detach', NEXTUNIT_COMMIT], check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise SystemExit(f'could not check out NextUnit-Bench {NEXTUNIT_COMMIT} into {repo}: {error}') from error
    head = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    if not head:
        raise SystemExit(f'{repo} is not a git checkout; the adapter needs NextUnit-Bench at commit {NEXTUNIT_COMMIT}')
    if head != NEXTUNIT_COMMIT:
        raise SystemExit(f'{repo} is at {head}; the adapter is pinned to NextUnit-Bench {NEXTUNIT_COMMIT} (v1.0)')
    manifest = repo / 'nextunit/benchmark/MANIFEST.sha256'
    if not manifest.is_file():
        raise SystemExit(f'{repo} is not a NextUnit-Bench checkout ({manifest} is missing)')
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    if digest != MANIFEST_SHA256:
        raise SystemExit(f'benchmark manifest hash {digest} differs from v1.0 ({MANIFEST_SHA256})')
    return repo


class NextUnitBenchAdapter:
    """Writes one Harbor task per selected NextUnit-Bench fold under ``output_dir``.

    ``task_ids`` (e.g. ``cmapss-fold-1``) and ``datasets`` (e.g. ``CMAPSS``) filter the 58 folds, ``limit`` keeps the
    first folds after filtering, and existing task directories are replaced only with ``overwrite``.
    """

    def __init__(self, repo: Path, output_dir: Path, *, task_ids: list[str] | None = None,
                 datasets: list[str] | None = None, limit: int | None = None, overwrite: bool = False,
                 runtime_variant: str = 'cpu', verifier_timeout_sec: float = 14400.0,
                 agent_network: str = 'allowlist', include_blocked: bool = False):
        if runtime_variant not in RUNTIME_VARIANTS:
            raise ValueError(f'runtime_variant must be one of {RUNTIME_VARIANTS}, not {runtime_variant!r}')
        if agent_network not in AGENT_NETWORKS:
            raise ValueError(f'agent_network must be one of {AGENT_NETWORKS}, not {agent_network!r}')
        self.agent_network, self.include_blocked = agent_network, include_blocked
        self.repo, self.output_dir = Path(repo), Path(output_dir)
        self.task_ids, self.datasets = task_ids, datasets
        self.limit, self.overwrite = limit, overwrite
        self.runtime_variant = runtime_variant
        self.verifier_timeout_sec = verifier_timeout_sec
        self.benchmark = self.repo / 'nextunit' / 'benchmark'

    # --- the benchmark definition (read only) -------------------------------------------------------------------
    def task_json(self, dataset: str) -> dict:
        return json.loads((self.benchmark / 'tasks' / dataset / 'task.json').read_text(encoding='utf-8'))

    def folds(self) -> list[Fold]:
        out = []
        for directory in sorted(p for p in (self.benchmark / 'tasks').iterdir() if p.is_dir()):
            out += [Fold(directory.name, k) for k in range(1, self.task_json(directory.name)['n_folds'] + 1)]
        return out

    def prepared_bytes(self, dataset: str) -> int:
        with open(self.benchmark / 'checksums' / 'prepared_sizes.csv', newline='') as handle:
            return next(int(r['bytes']) for r in csv.DictReader(handle) if r['dataset'] == dataset)

    def download_bytes(self, dataset: str) -> int:
        """Size of the first automatic route (the one ``fetch`` uses)."""
        sources = json.loads((self.repo / 'nextunit' / 'data' / 'sources.json').read_text())
        for route in sources[dataset]['routes']:
            if not route.get('manual'):
                return sum(int(item.get('bytes') or 0) for item in route['files'])
        return 0

    def constant_rule(self, dataset: str) -> str:
        metric = self.task_json(dataset)['metric']
        if metric in ('accuracy', 'balanced_accuracy'):
            return 'mode'
        if metric in ('mae', 'rmse'):
            return 'median'
        return 'zero'

    # --- lock files -----------------------------------------------------------------------------------------------
    def runtime_lock(self) -> str:
        """The predictors' runtime as installed in the agent image: the upstream lock (CPU or CUDA build of PyTorch)
        without its comment lines, so that nothing in the agent's image names its source."""
        if self.runtime_variant == 'cpu':
            text = self._cpu_lock()
        else:
            text = (self.repo / 'runtime' / 'requirements.lock').read_text()
        return '\n'.join(l for l in text.splitlines() if not l.startswith('#')) + '\n'

    def _cpu_lock(self) -> str:
        """runtime/requirements.lock with the CPU build of PyTorch: same versions, CUDA-only packages left out."""
        text = (self.repo / 'runtime' / 'requirements.lock').read_text()
        header = ('# NextUnit-Bench runtime/requirements.lock with the CPU build of PyTorch (Harbor adapter).\n'
                  '# Same versions as the paper; the CUDA-only packages of the CUDA build are left out.\n')
        lines = []
        for line in text.splitlines():
            if CUDA_ONLY.match(line):
                continue
            line = line.replace('https://download.pytorch.org/whl/cu126', 'https://download.pytorch.org/whl/cpu')
            line = re.sub(r'^(torch|torchaudio|torchvision)==([0-9.]+)\+cu126$', r'\1==\2+cpu', line)
            lines.append(line)
        if any('cu126' in line for line in lines):
            raise RuntimeError('a CUDA package remains in the CPU runtime lock')
        return header + '\n'.join(lines) + '\n'

    def tools_lock(self) -> str:
        """The tool environment of the converters: the runtime packages plus runtime/tools.lock (as upstream).
        It is used only in the build stages and the verifier image, never in the agent's image."""
        cpu = self._cpu_lock()
        tools = [l for l in (self.repo / 'runtime' / 'tools.lock').read_text().splitlines()
                 if l.strip() and not l.startswith('#')]
        return cpu + '# runtime/tools.lock\n' + '\n'.join(tools) + '\n'

    # --- generation -----------------------------------------------------------------------------------------------
    def render(self, text: str, fold: Fold) -> str:
        task = self.task_json(fold.dataset)
        prepared, download = self.prepared_bytes(fold.dataset), self.download_bytes(fold.dataset)
        values = {
            'TASK_NAME': fold.name, 'DATASET': fold.dataset, 'FOLD': str(fold.fold),
            'DATASET_SLUG': fold.dataset.lower().replace('_', '-'), 'MODE': task['mode'], 'METRIC': task['metric'],
            'NEXTUNIT_COMMIT': NEXTUNIT_COMMIT, 'MANIFEST_SHA256': MANIFEST_SHA256,
            'RUNTIME_VARIANT': 'CPU' if self.runtime_variant == 'cpu' else 'CUDA 12.6',
            'CONSTANT_RULE': self.constant_rule(fold.dataset),
            # Disk at run time: the prepared dataset (upper bound of either view) plus the runtime and agent tools.
            'STORAGE_MB': str(int(math.ceil((prepared + 20 * GIB) / 2 ** 20))),
            'VERIFIER_STORAGE_MB': str(int(math.ceil((prepared + 20 * GIB) / 2 ** 20))),
            # Downloads of tens of GB from slow official servers take hours (FIELD_MANUAL.md 1.4).
            'BUILD_TIMEOUT': f'{3600.0 + 900.0 * math.ceil(download / GIB):.1f}',
            'VERIFIER_TIMEOUT': f'{self.verifier_timeout_sec:.1f}',
            'AGENT_NETWORK': ('network_mode = "public"' if self.agent_network == 'public' else
                              'network_mode = "allowlist"\nallowed_hosts = [' +
                              ', '.join(f'"{h}"' for h in AGENT_ALLOWED_HOSTS) + ']'),
        }
        text = text.replace('{{COMMON_STAGES}}', (TEMPLATE / 'common_stages.Dockerfile').read_text().rstrip('\n'))
        for key, value in values.items():
            text = text.replace('{{' + key + '}}', value)
        if '{{' in text:
            raise RuntimeError(f'unfilled placeholder in {fold.name}: {re.findall(r"{{[A-Z_]+}}", text)}')
        return text

    def selected_folds(self) -> list[Fold]:
        folds = self.folds()
        if not self.include_blocked:
            folds = [f for f in folds if f.dataset not in BLOCKED_DATASETS]
        if self.task_ids:
            known = {f.local_id for f in folds}
            wanted = {t.strip().removeprefix(ORGANIZATION + '/').lower() for t in self.task_ids}
            blocked = sorted(t for t in wanted - known if t.rsplit('-fold-', 1)[0].upper().replace('-', '_')
                             in BLOCKED_DATASETS)
            if blocked:
                raise SystemExit(f'{", ".join(blocked)}: not generated by default ({"; ".join(BLOCKED_DATASETS.values())}); '
                                 'use --include-blocked')
            unknown = sorted(wanted - known)
            if unknown:
                raise SystemExit(f'unknown task IDs: {", ".join(unknown)} (known: {", ".join(sorted(known))})')
            folds = [f for f in folds if f.local_id in wanted]
        if self.datasets:
            chosen = {d.upper() for d in self.datasets}
            folds = [f for f in folds if f.dataset.upper() in chosen]
        if self.limit is not None:
            folds = folds[:self.limit]
        return folds

    def run(self) -> list[Path]:
        """Generate the selected folds under ``self.output_dir``; returns the task directories."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written, kept = [], 0
        for fold in self.selected_folds():
            target = self.output_dir / fold.local_id
            if target.exists() and not self.overwrite:
                print(f'{fold.name}\t{target}\t(exists, kept; use --overwrite to replace)')
                kept += 1
                continue
            written.append(self.generate(fold))
            print(f'{fold.name}\t{target}')
        print(f'{len(written)} task(s) written, {kept} kept, in {self.output_dir}')
        return written

    def generate(self, fold: Fold) -> Path:
        target = self.output_dir / fold.local_id
        if target.exists():
            if not self.overwrite:
                return target
            shutil.rmtree(target)
        (target / 'environment' / 'tools').mkdir(parents=True)
        (target / 'tests').mkdir()
        (target / 'solution').mkdir()
        def write(relative: str, text: str, mode: int = 0o644) -> None:
            path = target / relative
            path.write_text(text, encoding='utf-8')
            path.chmod(mode)

        write('task.toml', self.render((TEMPLATE / 'task.toml').read_text(), fold))
        # The agent's prompt is the paper's initial prompt, byte for byte; task.md and info.md are in /workspace.
        prompt = (self.benchmark / 'prompts' / 'initial_prompt.txt').read_text(encoding='utf-8')
        write('instruction.md', (TEMPLATE / 'instruction.md').read_text(encoding='utf-8').replace('{{INITIAL_PROMPT}}', prompt))

        write('environment/Dockerfile', self.render((TEMPLATE / 'environment' / 'Dockerfile').read_text(), fold))
        for name in ('compute_mcp_local.py', 'relink_workspace.py', 'strip_docstring.py'):
            write(f'environment/tools/{name}', (TEMPLATE / 'environment' / 'tools' / name).read_text())
        write('environment/runtime.lock', self.runtime_lock())
        write('environment/tools.lock', self.tools_lock())

        write('tests/Dockerfile', self.render((TEMPLATE / 'tests' / 'Dockerfile').read_text(), fold))
        write('tests/test.sh', self.render((TEMPLATE / 'tests' / 'test.sh').read_text(), fold), 0o755)
        write('tests/evaluate_submission.py', (TEMPLATE / 'tests' / 'evaluate_submission.py').read_text())
        write('tests/runtime.lock', self.runtime_lock())
        write('tests/tools.lock', self.tools_lock())

        write('solution/solve.sh', self.render((TEMPLATE / 'solution' / 'solve.sh').read_text(), fold), 0o755)
        write('solution/constant_artifact.py',
              (self.repo / 'nextunit' / 'selfcheck' / 'constant_artifact' / 'artifact.py').read_text())
        return target
