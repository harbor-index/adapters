"""Command line of the NextUnit-Bench adapter.

    uv run nextunit-bench --output-dir ../../datasets/nextunit-bench                # 52 folds (CFRP, MATWI blocked)
    uv run nextunit-bench --output-dir ... --split parity                          # the parity subset
    uv run nextunit-bench --output-dir ... --task-ids cmapss-fold-1 cwru-fold-2    # selected folds
    uv run nextunit-bench --output-dir ... --datasets CMAPSS CWRU --limit 3
"""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from .adapter import AGENT_NETWORKS, ORGANIZATION, RUNTIME_VARIANTS, NextUnitBenchAdapter, ensure_repo

DEFAULT_OUTPUT_DIR = Path('datasets') / 'nextunit-bench'
PARITY_IDS = Path(__file__).resolve().parents[2] / 'parity_task_ids.txt'


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Convert NextUnit-Bench v1.0 folds into Harbor tasks.')
    parser.add_argument('--output-dir', type=Path, default=DEFAULT_OUTPUT_DIR,
                        help=f'directory for the generated tasks (default: {DEFAULT_OUTPUT_DIR})')
    parser.add_argument('--task-ids', nargs='+', default=None,
                        help='folds to generate, as task IDs (cmapss-fold-1) or names (nextunit-bench/cmapss-fold-1)')
    parser.add_argument('--datasets', nargs='+', default=None, help='only these datasets (e.g. CMAPSS CWRU)')
    parser.add_argument('--split', choices=('full', 'parity'), default='full',
                        help='full: all buildable folds (52 of 58); parity: the folds listed in parity_task_ids.txt')
    parser.add_argument('--limit', type=int, default=None, help='at most this many tasks, after filtering')
    parser.add_argument('--overwrite', action='store_true', help='replace existing task directories')
    parser.add_argument('--runtime-variant', choices=RUNTIME_VARIANTS, default='cpu',
                        help='PyTorch build of the predictors\' runtime (cpu: no GPU in the task, the default; '
                             'cuda: the exact upstream lock, for GPU hosts)')
    parser.add_argument('--agent-network', choices=AGENT_NETWORKS, default='allowlist',
                        help='allowlist (default): during development the agent reaches only the Python package '
                             'indexes and its model API; public: the whole internet, as in the original benchmark')
    parser.add_argument('--include-blocked', action='store_true',
                        help='also generate folds whose data cannot currently be built (CFRP, MATWI)')
    parser.add_argument('--verifier-timeout-sec', type=float, default=14400.0,
                        help='upper bound on the deployment phase (the original protocol sets none)')
    parser.add_argument('--nextunit-repo', type=Path, default=None,
                        help='existing NextUnit-Bench checkout at v1.0 (default: clone into a temporary cache)')
    return parser.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    task_ids = args.task_ids
    if args.split == 'parity':
        parity = [line.strip() for line in PARITY_IDS.read_text().splitlines()
                  if line.strip() and not line.startswith('#')]
        if task_ids:
            wanted = {t.strip().removeprefix(ORGANIZATION + '/').lower() for t in task_ids}
            task_ids = [t for t in parity if t in wanted]
        else:
            task_ids = parity
    repo = ensure_repo(args.nextunit_repo, Path(tempfile.gettempdir()) / 'nextunit-bench-adapter')
    adapter = NextUnitBenchAdapter(repo, args.output_dir, task_ids=task_ids, datasets=args.datasets,
                                   limit=args.limit, overwrite=args.overwrite, runtime_variant=args.runtime_variant,
                                   verifier_timeout_sec=args.verifier_timeout_sec, agent_network=args.agent_network,
                                   include_blocked=args.include_blocked)
    adapter.run()


if __name__ == '__main__':
    main()
