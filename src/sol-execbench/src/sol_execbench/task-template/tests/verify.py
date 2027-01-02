"""Package a Python submission, run the upstream CLI and check every trace."""

import ast
import json
import math
import statistics
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path


def calling_convention(code: str, default: bool) -> bool:
    """Read a literal flag without importing the submitted module."""
    values = []
    for node in ast.parse(code).body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(
                isinstance(t, ast.Name) and t.id == "destination_passing_style" for t in targets
            ):
                if not isinstance(node.value, ast.Constant) or type(node.value.value) is not bool:
                    raise ValueError("destination_passing_style must be a literal True or False")
                values.append(node.value.value)
    if len(values) > 1:
        raise ValueError("Declare destination_passing_style only once")
    return values[0] if values else default


def positive(value) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def check_traces(
    workloads: Path, trace_file: Path, definition: str, solution: str, benchmark_reference: bool
) -> dict:
    expected = Counter(
        json.loads(line)["uuid"] for line in workloads.read_text().splitlines() if line.strip()
    )
    observed = Counter()
    latencies, speedups = [], []
    for line in trace_file.read_text().splitlines():
        if not line.strip():
            continue
        trace = json.loads(line)
        if trace.get("definition") != definition or trace.get("solution") != solution:
            raise ValueError("Unexpected definition or solution in trace")
        uuid = trace["workload"]["uuid"]
        observed[uuid] += 1
        evaluation = trace.get("evaluation") or {}
        status = evaluation.get("status")
        if status != "PASSED":
            raise ValueError(f"Workload {uuid} has status {status or 'missing'}")
        # The CLI uses zero for unavailable reference timings, even for PASSED.
        perf = evaluation.get("performance") or {}
        latency = perf.get("latency_ms")
        reference = perf.get("reference_latency_ms")
        if positive(latency):
            latencies.append(latency)
            if benchmark_reference and positive(reference) and positive(reference / latency):
                speedups.append(reference / latency)
    if not expected or observed != expected:
        raise ValueError(
            f"Workload mismatch: missing {expected - observed}, extra {observed - expected}"
        )

    total = expected.total()
    return {
        "workloads": total,
        "benchmark_reference": benchmark_reference,
        "latency_count": len(latencies),
        "latency_geomean_ms": statistics.geometric_mean(latencies)
        if len(latencies) == total
        else None,
        "speedup_count": len(speedups),
        "speedup_geomean": statistics.geometric_mean(speedups) if len(speedups) == total else None,
    }


def package_solution(code: str, meta: dict) -> dict:
    name = meta["definition_name"]
    return {
        "name": f"harbor_{name}",
        "definition": name,
        "author": "harbor-sol_execbench-adapter",
        "description": "Candidate solution generated inside Harbor.",
        "spec": {
            "languages": ["pytorch"],
            "target_hardware": ["LOCAL"],
            "entry_point": "solution.py::run",
            "dependencies": ["torch"],
            "destination_passing_style": calling_convention(
                code, meta["destination_passing_style"]
            ),
        },
        "sources": [{"path": "solution.py", "content": code}],
    }


def verify(workspace: Path, tests: Path, logs: Path) -> None:
    meta = json.loads((tests / "task_meta.json").read_text())
    payload = package_solution((workspace / "solution.py").read_text(encoding="utf-8"), meta)
    solution = workspace / "solution.json"
    solution.write_text(json.dumps(payload))
    problem = tests / "problem"
    workloads = problem / "workload.jsonl"
    traces = logs / "benchmark.jsonl"
    command = [
        os.environ.get("HARBOR_SOLEXECBENCH_BIN", "sol-execbench"),
        "--definition",
        problem / "definition.json",
        "--workload",
        workloads,
        "--solution",
        solution,
        "--config",
        tests / "bench_config.json",
        "--timeout",
        str(meta["evaluation_timeout_sec"]),
        "--json",
    ]
    stderr = logs / "benchmark.stderr"
    with traces.open("w") as out, stderr.open("w") as err:
        result = subprocess.run(command, stdout=out, stderr=err)
    if result.returncode:
        detail = stderr.read_text(errors="replace")[-2000:]
        raise RuntimeError(
            f"sol-execbench exited with {result.returncode}. See benchmark.stderr.\n{detail}"
        )
    config = json.loads((tests / "bench_config.json").read_text())
    summary = check_traces(
        workloads, traces, payload["definition"], payload["name"], config["benchmark_reference"]
    )
    (logs / "performance.json").write_text(json.dumps(summary, allow_nan=False) + "\n")


if __name__ == "__main__":
    verify(*map(Path, sys.argv[1:]))
