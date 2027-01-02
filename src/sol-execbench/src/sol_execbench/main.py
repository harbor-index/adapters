from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import SOLExecBenchAdapter, resolve_benchmark_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert SOL-ExecBench problems into Harbor task directories."
    )
    parser.add_argument(
        "--benchmark-dir",
        type=Path,
        default=None,
        help="Path to data/benchmark in the pinned SOL-ExecBench Git checkout.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/sol-execbench"),
        help="Output directory for Harbor task directories.",
    )
    parser.add_argument(
        "--category",
        nargs="+",
        choices=["FlashInfer-Bench", "L1", "L2", "Quant"],
        default=None,
        help="Only export selected benchmark categories.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of exported tasks after filtering.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only export specified upstream IDs or generated task directory names.",
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--split",
        choices=["standard", "full", "parity"],
        default="standard",
        help="Export 216 tasks (standard), all 235 (full), or an agreed subset of standard (parity).",
    )
    scope.add_argument(
        "--historical-subset",
        dest="split",
        action="store_const",
        const="historical",
        help="Generate the 194-task subset used in the original oracle experiment.",
    )
    scope.add_argument(
        "--include-unstable",
        dest="split",
        action="store_const",
        const="full",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing task directories.",
    )
    parser.add_argument(
        "--verifier-timeout-sec",
        type=int,
        help="Override the verifier budget for every task in seconds "
        "(minimum 2, defaults to 43200 for FlashInfer 014, 21600 for other "
        "FlashInfer tasks and 3600 elsewhere).",
    )
    parser.add_argument(
        "--memory-mb",
        type=int,
        help="Override host memory in MiB for every generated environment "
        "(786432 for FlashInfer 014, 98304 for other FlashInfer tasks, 65536 elsewhere).",
    )
    parser.add_argument(
        "--agent-timeout-sec",
        type=int,
        default=3600,
        help="Positive agent timeout in seconds (default 3600).",
    )
    parser.add_argument(
        "--benchmark-reference",
        action="store_true",
        help="Also time the reference to report speedup in the traces (can be very slow).",
    )
    parser.add_argument(
        "--flashinfer-trace-dir",
        type=Path,
        help="Verify a local FlashInfer cache and stage only required tensors in tests/",
    )
    parser.add_argument(
        "--parity-ids-file", type=Path, help="Private agreed subset, one ID per line."
    )
    args = parser.parse_args()
    if args.agent_timeout_sec < 1:
        parser.error("--agent-timeout-sec must be positive")
    if args.split == "parity":
        if (
            not args.parity_ids_file
            or args.category
            or args.task_ids
            or args.limit is not None
        ):
            parser.error(
                "--split parity requires --parity-ids-file without other filters"
            )
        ids = args.parity_ids_file.read_text().splitlines()
        args.task_ids = [line.strip() for line in ids if line.strip()]
        if not args.task_ids or len(set(args.task_ids)) != len(args.task_ids):
            parser.error("The parity selection must contain distinct, nonempty IDs")
    elif args.parity_ids_file:
        parser.error("--parity-ids-file requires --split parity")

    benchmark_dir = resolve_benchmark_dir(args.benchmark_dir)
    adapter = SOLExecBenchAdapter(
        benchmark_dir=benchmark_dir,
        output_dir=args.output_dir,
        split="standard" if args.split == "parity" else args.split,
        categories=args.category,
        limit=args.limit,
        verifier_timeout_sec=args.verifier_timeout_sec,
        agent_timeout_sec=args.agent_timeout_sec,
        memory_mb=args.memory_mb,
        benchmark_reference=args.benchmark_reference,
        flashinfer_trace_dir=args.flashinfer_trace_dir,
    )
    adapter.run(args.task_ids, overwrite=args.overwrite)


if __name__ == "__main__":
    main()
