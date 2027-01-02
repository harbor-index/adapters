"""CPU-only checks for generated tasks, using a stub in place of GPU execution."""

import asyncio
import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sol_execbench.adapter import (
    SNAPSHOT_FILES,
    SOL_EXECBENCH_GIT_COMMIT,
    SOLExecBenchAdapter,
    check_dataset,
)


class AdapterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in (".git", "src/sol_execbench", "workspace"):
            (self.root / name).mkdir(parents=True)
        for name in SNAPSHOT_FILES:
            (self.root / name).touch()
        (self.root / "src/sol_execbench/__init__.py").touch()
        self.data = self.root / "data/benchmark"
        problem = self.data / "L1/052_example"
        problem.mkdir(parents=True)
        (problem / "definition.json").write_text(
            json.dumps(
                {
                    "name": "example",
                    "inputs": {"x": {}, "y": {}},
                    "outputs": {"z": {}},
                    "hf_id": "",
                }
            )
        )
        (problem / "reference.py").write_text(
            "def run(x, y):\n    return x + y  # first stream\n"
        )
        (problem / "workload.jsonl").write_text('{"uuid":"a"}\n{"uuid":"b"}\n')
        self.out = self.root / "tasks"
        with patch(
            "subprocess.check_output",
            side_effect=[
                SOL_EXECBENCH_GIT_COMMIT,
                "",
                "src/sol_execbench/__init__.py\0",
            ],
        ):
            adapter = SOLExecBenchAdapter(
                self.data, self.out, verifier_timeout_sec=4200, benchmark_reference=True
            )
        self.adapter = adapter
        self.record = adapter.discover()[0]
        self.task = adapter.generate_task(self.record)
        self.tests = self.task / "tests"
        self.work = self.root / "workspace"
        self.logs = self.root / "logs"
        self.cli = self.root / "cli"
        self.cli.write_text("""#!/bin/bash
set -eu
printf '%s\\n' "$@" > "$HARBOR_WORKSPACE_DIR/arguments"
echo "$TRACES"
exit "$STATUS"
""")
        self.cli.chmod(0o755)

    @unittest.skipUnless(importlib.util.find_spec("harbor"), "requires Harbor 0.30.0")
    def test_harbor_network_plan(self):
        from harbor.models.task.task import Task
        from harbor.models.trial.config import (
            AgentConfig,
            EnvironmentConfig,
            VerifierConfig,
        )
        from harbor.trial.network_policy import resolve_trial_network_plan

        cfg = Task(self.task).config
        plan = resolve_trial_network_plan(
            cfg,
            AgentConfig(name="oracle"),
            EnvironmentConfig(type="docker"),
            VerifierConfig(),
            None,
            verifier_mode=cfg.verifier.environment_mode,
        )
        for policy in (
            plan.agent_env_baseline,
            plan.agent_phase,
            plan.verifier_env_baseline,
            plan.verifier_phase,
        ):
            self.assertEqual(policy.network_mode.value, "no-network")
            self.assertEqual(policy.allowed_hosts, [])

    @unittest.skipUnless(importlib.util.find_spec("harbor"), "requires Harbor 0.30.0")
    def test_harbor_handoff(self):
        """Run Harbor's real collector and uploader with local transfer endpoints."""
        from harbor.models.task.task import Task
        from harbor.trial.artifact_handler import ArtifactHandler
        from sol_execbench.audit_oracle import check_handoff

        task = Task(self.task)
        handler = ArtifactHandler(
            artifacts=task.config.artifacts, logger=logging.getLogger()
        )
        staged = self.root / "artifacts"
        mounted = staged / "logs/artifacts"
        (mounted / "nested").mkdir(parents=True)
        (mounted / ".hidden").touch()
        (mounted / "nested/note").touch()
        src = AsyncMock(os=task.config.environment.os)
        src.is_path_mounted = lambda source, path: path == mounted
        src.service_is_dir.side_effect = lambda source, **_: source == "/logs/artifacts"
        reference = self.task / "solution/reference.py"

        async def download_file(*, source_path, target_path, **_):
            self.assertEqual(source_path, "/workspace/solution.py")
            shutil.copyfile(reference, target_path)

        async def download_dir(*, source_dir, target_dir, exclude, **_):
            self.assertEqual(source_dir, "/logs/artifacts")
            self.assertNotEqual(target_dir, mounted)
            subprocess.run(
                [
                    "tar",
                    "cf",
                    self.root / "publish.tar",
                    *(f"--exclude={pattern}" for pattern in exclude),
                    "-C",
                    mounted,
                    ".",
                ],
                check=True,
            )
            subprocess.run(
                ["tar", "xf", self.root / "publish.tar", "-C", target_dir], check=True
            )

        src.service_download_file.side_effect = download_file
        src.service_download_dir_with_exclusions.side_effect = download_dir
        dest = AsyncMock()
        received = {}

        async def upload_file(*, source_path, target_path):
            received[target_path] = source_path.read_bytes()

        async def upload_dir(*, source_dir, target_dir):
            received[target_dir] = list(source_dir.iterdir())

        dest.upload_file.side_effect = upload_file
        dest.upload_dir.side_effect = upload_dir

        async def transfer():
            await handler.download_artifacts(
                src, staged, source_artifacts_dir="/logs/artifacts"
            )
            await handler.upload_artifacts(
                dest,
                staged,
                source_artifacts_dir="/logs/artifacts",
                target_artifacts_dir="/logs/artifacts",
            )

        asyncio.run(transfer())
        self.assertEqual(
            received,
            {"/workspace/solution.py": reference.read_bytes(), "/logs/artifacts": []},
        )
        self.assertTrue(check_handoff(self.root, self.task))

    def test_hardware_selection(self):
        for category, size in (
            ("L1", 94),
            ("L2", 82),
            ("Quant", 33),
            ("FlashInfer-Bench", 26),
        ):
            for number in range(1, size + 1):
                problem = self.data / category / f"{number:03d}_example"
                if problem != self.record.problem_dir:
                    shutil.copytree(self.record.problem_dir, problem)
        standard = self.adapter.discover()
        full = self.adapter.discover(full=True)
        self.assertEqual((len(standard), len(full)), (216, 235))
        excluded = {r.problem_id for r in full} - {r.problem_id for r in standard}
        self.assertEqual(
            excluded,
            {
                "L1/026_example",
                "L1/028_example",
                "L2/025_example",
                "L2/028_example",
                *(f"Quant/{i:03d}_example" for i in [8, 9, 18, 19, 20, *range(24, 34)]),
            },
        )
        self.adapter.split = "historical"
        self.assertEqual(len(self.adapter.discover()), 194)
        self.adapter.split = "full"
        self.assertEqual(self.adapter.discover(), full)

    def test_filters_follow_scope(self):
        with self.assertRaisesRegex(ValueError, "selection cannot be empty"):
            self.adapter.run([])
        omitted = self.data / "L1/026_large"
        shutil.copytree(self.record.problem_dir, omitted)
        self.adapter.limit = 1
        with patch("sol_execbench.adapter.check_dataset") as validate:
            with self.assertRaisesRegex(ValueError, "excluded"):
                self.adapter.run(["L1/026_large"])
            self.assertEqual(len(validate.call_args.args[0]), 2)
            self.adapter.split = "full"
            self.adapter.output_dir = self.root / "full"
            self.adapter.run(["l1-026-large"])
            self.assertTrue(
                (self.adapter.output_dir / "l1-026-large/task.toml").is_file()
            )

    def test_cli_selection(self):
        from sol_execbench.main import main

        for options, selection in [
            ([], "standard"),
            (["--split", "standard"], "standard"),
            (["--split", "full"], "full"),
            (["--include-unstable"], "full"),
            (["--historical-subset"], "historical"),
        ]:
            with (
                patch("sys.argv", ["sol-execbench", *options]),
                patch(
                    "sol_execbench.main.resolve_benchmark_dir", return_value=self.data
                ),
                patch("sol_execbench.main.SOLExecBenchAdapter") as adapter,
            ):
                main()
                self.assertEqual(adapter.call_args.kwargs["split"], selection)
        with (
            patch(
                "sys.argv", ["sol-execbench", "--split", "full", "--historical-subset"]
            ),
            patch("sys.stderr"),
            self.assertRaises(SystemExit),
        ):
            main()

    def test_invalid_agent_timeout_stops_before_generation(self):
        from sol_execbench.main import main

        for value in ("0", "-1"):
            with self.assertRaisesRegex(ValueError, "Agent timeout"):
                SOLExecBenchAdapter(self.data, self.out, agent_timeout_sec=int(value))
            with (
                self.subTest(value=value),
                patch("sys.argv", ["sol-execbench", "--agent-timeout-sec", value]),
                patch("sys.stderr"),
                patch("sol_execbench.main.resolve_benchmark_dir") as resolve,
            ):
                with self.assertRaises(SystemExit) as failure:
                    main()
                self.assertEqual(failure.exception.code, 2)
                resolve.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    def test_private_wheel_install_keeps_public_file_modes_stable(self):
        installed = self.root / "installed"
        shutil.copytree(self.adapter.template_dir, installed)
        self.adapter.t_docker_compose = installed / "environment/docker-compose.yaml"
        self.adapter.t_test = installed / "tests/test.sh"
        self.record.workload_path.chmod(0o600)
        snapshot = Path("src/sol_execbench/__init__.py")
        for mode in (0o600, 0o644, 0o664):
            with self.subTest(mode=mode):
                for path in (
                    self.adapter.t_docker_compose,
                    installed / "tests/verify.py",
                    self.root / snapshot,
                    self.root / "uv.lock",
                ):
                    path.chmod(mode)
                task = self.adapter.generate_task(self.record, overwrite=True)
                for file in (
                    task / "environment/docker-compose.yaml",
                    task / "environment/sol_execbench" / snapshot,
                    task / "environment/sol_execbench/uv.lock",
                    task / "tests/verify.py",
                ):
                    self.assertEqual(file.stat().st_mode & 0o777, 0o644)
                self.assertEqual(task.stat().st_mode & 0o777, 0o700)
                workload = task / "tests/problem/workload.jsonl"
                self.assertEqual(workload.stat().st_mode & 0o777, 0o600)

    def test_parity_selection(self):
        from sol_execbench.main import main

        ids = self.root / "ids.txt"
        ids.write_text(self.record.problem_id + "\n")
        args = ["sol-execbench", "--split", "parity", "--parity-ids-file", str(ids)]
        with (
            patch("sys.argv", args),
            patch("sol_execbench.main.resolve_benchmark_dir", return_value=self.data),
            patch("sol_execbench.main.SOLExecBenchAdapter") as adapter,
        ):
            main()
            self.assertEqual(adapter.call_args.kwargs["split"], "standard")
            adapter.return_value.run.assert_called_once_with(
                [self.record.problem_id], overwrite=False
            )
        with patch("sol_execbench.adapter.check_dataset"):
            with self.assertRaisesRegex(ValueError, "more than once"):
                self.adapter.run([self.record.problem_id, self.record.harbor_task_id])
            extra = self.out / "old-task"
            extra.mkdir()
            (extra / "task.toml").touch()
            with self.assertRaisesRegex(ValueError, "mixing"):
                self.adapter.run([self.record.problem_id])

    def test_checkout(self):
        with self.assertRaisesRegex(ValueError, "complete"):
            SOLExecBenchAdapter(self.root / "standalone", self.out)
        for revision, status in [
            ("wrong", ""),
            (SOL_EXECBENCH_GIT_COMMIT, " M src/file"),
        ]:
            with patch("subprocess.check_output", side_effect=[revision, status]):
                with self.assertRaises(ValueError):
                    SOLExecBenchAdapter(self.data, self.out)

    def test_generation(self):
        cfg = tomllib.loads((self.task / "task.toml").read_text())
        self.assertEqual(
            cfg["task"]["authors"],
            [{"name": "SOL-ExecBench paper authors (arXiv:2603.19173)"}],
        )
        self.assertEqual(
            cfg["artifacts"],
            [
                {"source": "/workspace/solution.py", "exclude": ["*"]},
                {
                    "source": "/logs/artifacts",
                    "destination": "empty-publish",
                    "exclude": ["*"],
                },
            ],
        )
        for section in ("environment", "agent", "verifier"):
            self.assertEqual(cfg[section]["network_mode"], "no-network")
        self.assertEqual(cfg["verifier"]["environment_mode"], "separate")
        self.assertEqual(cfg["verifier"]["timeout_sec"], 4200)
        self.assertEqual(cfg["environment"]["gpus"], 1)
        self.assertTrue(
            json.loads((self.tests / "bench_config.json").read_text())[
                "benchmark_reference"
            ]
        )
        self.assertIsNone(
            json.loads((self.tests / "problem/definition.json").read_text())["hf_id"]
        )
        prompt = (self.task / "instruction.md").read_text()
        self.assertIn("def run(x, y):", prompt)
        self.assertIn("def run(x, y, z):", prompt)
        self.assertIn("destination_passing_style = True", prompt)
        self.assertEqual(self.task.stat().st_mode & 0o077, 0)
        subprocess.run(
            ["bash", self.task / "solution/solve.sh"],
            check=True,
            env=dict(os.environ, HARBOR_WORKSPACE_DIR=str(self.work)),
        )
        self.assertEqual(
            (self.work / "solution.py").read_bytes(),
            self.record.reference_path.read_bytes(),
        )
        self.assertFalse((self.tests / "problem/reference.py").exists())

    def test_local_batch_requires_tasks(self):
        script = Path(__file__).resolve().parents[1] / "validate_local_oracle_batch.py"
        result = subprocess.run(
            [sys.executable, script, self.work], capture_output=True
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"No generated tasks", result.stderr)

    def test_missing_local_tensors(self):
        item = {
            "type": "safetensors",
            "path": "data/flashinfer-trace/blob/workloads/a.safetensors",
        }
        (self.tests / "problem/workload.jsonl").write_text(
            json.dumps({"inputs": {"a": item}})
        )
        script = Path(__file__).resolve().parents[1] / "validate_local_oracle.py"
        result = subprocess.run(
            [sys.executable, script, self.task],
            capture_output=True,
            env=dict(
                os.environ,
                HARBOR_SOLEXECBENCH_SRC="",
                FLASHINFER_TRACE_DIR="",
                HARBOR_PYTHON_BIN=sys.executable,
            ),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"This task needs FlashInfer tensors", result.stderr)

    def test_local_oracle_reports_malformed_traces(self):
        script = Path(__file__).resolve().parents[1] / "validate_local_oracle.py"
        python = self.root / "python"
        python.symlink_to(sys.executable)
        cli = self.root / "sol-execbench"
        cli.write_text(
            "#!/bin/bash\n"
            "printf '\\xff\\n'\n"
            "echo 'null'\n"
            'echo \'{"evaluation": 5, "workload": "invalid"}\'\n'
            'echo \'{"evaluation": {"status": "FAILED", "log": 1}}\'\n'
        )
        cli.chmod(0o755)
        result = subprocess.run(
            [sys.executable, script, self.task, "--python", python],
            env=dict(os.environ, HARBOR_SOLEXECBENCH_SRC="", FLASHINFER_TRACE_DIR=""),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(report["reward"], "0")
        self.assertIn("2 invalid records", report["trace_error"])
        self.assertEqual(report["observed_workloads"], 2)
        failures = report["failed_workloads"]
        self.assertEqual([row["status"] for row in failures], ["MISSING", "FAILED"])
        self.assertTrue(all(row["uuid"] is None for row in failures))

    def test_upstream_docker_runtime(self):
        env = self.task / "environment"
        image = (env / "Dockerfile").read_text()
        self.assertIn("FROM nvidia/cuda:13.1.1-cudnn-devel-ubuntu24.04", image)
        for item in (
            "libblas-dev",
            "liblapack-dev",
            "build-essential",
            "python3-dev",
            "cmake",
            "ninja-build",
            "ccache",
            "nvcc --version",
            "COPY --from=ghcr.io/astral-sh/uv:0.11.26",
            "git clone --depth 1 -b v4.4.1 https://github.com/NVIDIA/cutlass.git",
            "/usr/local/cutlass/include",
            "UV_PROJECT_ENVIRONMENT=/venv",
            "/lib/python3.12/site-packages/include",
            "/venv/lib/python3.12/site-packages/nvidia/cu13/lib",
            'PYTHONPATH="/sol-execbench/src"',
            'PATH="/venv/bin:${PATH}"',
        ):
            self.assertIn(item, image)
        # A later sync would restore the lockfile's default Triton.
        commands = [
            "uv sync --frozen --no-install-project --all-groups",
            "COPY sol_execbench/src/ ./src/",
            "uv sync --frozen --no-editable --all-groups",
            'uv pip uninstall --python "$UV_PROJECT_ENVIRONMENT" triton',
            "fbtriton==3.7.1",
            "--force-reinstall",
            "nvidia-cutlass-dsl-libs-cu13==4.4.2",
        ]
        positions = [image.index(c) for c in commands]
        self.assertEqual(positions, sorted(positions))
        # Keep downloaded wheels out of the final image in both install steps.
        install_steps = " ".join(image.replace("\\\n", " ").split())
        for sync in (commands[0], commands[2]):
            self.assertIn(
                f"RUN --mount=type=cache,target=/root/.cache/uv {sync}", install_steps
            )
        self.assertNotIn("uv sync", image[positions[-1] :])
        self.assertNotIn("ENTRYPOINT", image)
        self.assertNotIn("sudo", image)
        compose = (env / "docker-compose.yaml").read_text()
        self.assertIn("count: 1", compose)
        for item in ("privileged:", "ipc: host", "volumes:", "count: all"):
            self.assertNotIn(item, compose)

    def test_trace_visibility(self):
        docker = self.task / "environment/Dockerfile"
        self.assertNotIn("hf download", docker.read_text())
        self.assertIn("HF_HUB_OFFLINE=1", docker.read_text())
        self.assertTrue(
            (self.task / "environment/sol_execbench/THIRD_PARTY_NOTICES.txt").is_file()
        )
        path = "blob/workloads/example/input.safetensors"
        item = {"type": "safetensors", "path": "data/flashinfer-trace/" + path}
        row = {"uuid": "a", "inputs": {"input": item}}
        self.record.workload_path.write_text(json.dumps(row))
        self.adapter.generate_task(self.record, overwrite=True)
        self.assertIn(path, docker.read_text())
        self.assertIn("RUN /venv/bin/hf download", docker.read_text())
        self.assertIn(
            "--local-dir /sol-execbench/data/flashinfer-trace", docker.read_text()
        )
        self.assertNotIn("workloads/*", docker.read_text())
        local = self.root / "trace"
        (local / path).parent.mkdir(parents=True)
        (local / path).write_bytes(b"example")
        (local / "definition.json").write_text("unused")
        self.adapter.flashinfer_trace_dir = local
        with patch("sol_execbench.adapter.check_dataset"):
            with self.assertRaisesRegex(ValueError, "FlashInfer workload"):
                self.adapter.run(overwrite=True)
        self.adapter.generate_task(self.record, overwrite=True)
        self.assertNotIn("hf download", docker.read_text())
        self.assertEqual(
            (self.tests / "flashinfer-trace" / path).read_bytes(), b"example"
        )
        self.assertFalse((self.tests / "flashinfer-trace/definition.json").exists())
        self.assertFalse(list((self.task / "environment").rglob("*.safetensors")))

    def test_verifier_budgets(self):
        for category, override, outer, inner in (
            ("L1", None, 3600, 3540),
            ("FlashInfer-Bench", None, 21600, 21540),
            ("FlashInfer-Bench", 3600, 3600, 3540),
            ("FlashInfer-Bench", 2, 2, 1),
        ):
            with self.subTest(category=category, override=override):
                self.record.category = category
                self.adapter.verifier_timeout_sec = override
                task = self.adapter.generate_task(self.record, overwrite=True)
                cfg = tomllib.loads((task / "task.toml").read_text())
                meta = json.loads((task / "tests/task_meta.json").read_text())
                self.assertEqual(cfg["verifier"]["timeout_sec"], outer)
                self.assertEqual(meta["evaluation_timeout_sec"], inner)
                self.assertEqual(cfg["agent"]["timeout_sec"], 3600)
        with self.assertRaisesRegex(ValueError, "at least two"):
            SOLExecBenchAdapter(self.data, self.out, verifier_timeout_sec=1)

    def test_host_memory_and_expensive_flashinfer_budget(self):
        self.record.category = "FlashInfer-Bench"
        self.record.problem_name = "014_example"
        for budget, memory, expected in [
            (None, None, (43200, 43140, 786432)),
            (3600, None, (3600, 3540, 786432)),
            (None, 8192, (43200, 43140, 8192)),
            (7200, 16384, (7200, 7140, 16384)),
        ]:
            self.adapter.verifier_timeout_sec = budget
            self.adapter.memory_mb = memory
            task = self.adapter.generate_task(self.record, overwrite=True)
            cfg = tomllib.loads((task / "task.toml").read_text())
            meta = json.loads((task / "tests/task_meta.json").read_text())
            self.assertEqual(
                (
                    cfg["verifier"]["timeout_sec"],
                    meta["evaluation_timeout_sec"],
                    cfg["environment"]["memory_mb"],
                ),
                expected,
            )
        with self.assertRaisesRegex(ValueError, "memory"):
            SOLExecBenchAdapter(self.data, self.out, memory_mb=0)

    def test_snapshot_validation(self):
        self.record.definition["reference"] = self.record.reference_path.read_text()
        with self.assertRaisesRegex(ValueError, "complete upstream export"):
            check_dataset([self.record])
        self.record.definition["reference"] = "different"
        with self.assertRaisesRegex(ValueError, "Reference differs"):
            check_dataset([self.record])
        self.assertFalse(self.record.historical)
        self.record.problem_name = "001_other"
        self.assertTrue(self.record.historical)

    def run_verifier(
        self,
        code,
        *,
        ids=("a", "b"),
        evaluation="PASSED",
        status=0,
        timings=None,
        definition="example",
        solution="harbor_example",
    ):
        if code is not None:
            (self.work / "solution.py").write_bytes(code)
        timings = timings or {}
        traces = [
            json.dumps(
                {
                    "definition": definition,
                    "solution": solution,
                    "workload": {"uuid": uuid},
                    "evaluation": {
                        "status": evaluation,
                        "performance": timings.get(uuid),
                    }
                    if evaluation
                    else None,
                }
            )
            for uuid in ids
        ]
        env = dict(
            os.environ,
            HARBOR_WORKSPACE_DIR=str(self.work),
            HARBOR_TESTS_DIR=str(self.tests),
            HARBOR_VERIFIER_LOGS_DIR=str(self.logs),
            HARBOR_PYTHON_BIN=sys.executable,
            HARBOR_SOLEXECBENCH_BIN=str(self.cli),
            TRACES="\n".join(traces),
            STATUS=str(status),
        )
        subprocess.run(
            ["bash", self.tests / "test.sh"], env=env, check=True, capture_output=True
        )
        reward = (self.logs / "reward.txt").read_text().strip()
        if reward == "0":
            self.assertTrue((self.logs / "error.txt").read_text())
        return reward

    def test_explicit_and_default_calling_conventions(self):
        for code, dps in [
            (b"def run(x, z): return x + z", False),
            (b"destination_passing_style = False\ndef run(x, y): return x + y", False),
            (
                b"destination_passing_style = True\ndef run(x, y, renamed): renamed.copy_(x+y)",
                True,
            ),
        ]:
            self.assertEqual(self.run_verifier(code), "1")
            spec = json.loads((self.work / "solution.json").read_text())["spec"]
            self.assertIs(spec["destination_passing_style"], dps)
        args = (self.work / "arguments").read_text().splitlines()
        self.assertEqual(args[args.index("--timeout") + 1], "4140")
        self.assertEqual(
            args[args.index("--config") + 1], str(self.tests / "bench_config.json")
        )

    def test_performance_coverage(self):
        code = b"def run(x, y): return x + y"
        timings = {
            "a": {"latency_ms": 1.0, "reference_latency_ms": 2.0},
            "b": {"latency_ms": 4.0, "reference_latency_ms": 32.0},
        }
        path = self.logs / "performance.json"
        self.assertEqual(self.run_verifier(code, timings=timings), "1")
        summary = json.loads(path.read_text())
        self.assertAlmostEqual(summary["latency_geomean_ms"], 2)
        self.assertAlmostEqual(summary["speedup_geomean"], 4)
        for missing in (0, float("inf"), None):
            timings["b"]["reference_latency_ms"] = missing
            self.assertEqual(self.run_verifier(code, timings=timings), "1")
            summary = json.loads(path.read_text())
            self.assertEqual(summary["speedup_count"], 1)
            self.assertIsNone(summary["speedup_geomean"])
        (self.tests / "bench_config.json").write_text('{"benchmark_reference": false}')
        self.assertEqual(self.run_verifier(code, timings=timings), "1")
        self.assertEqual(json.loads(path.read_text())["speedup_count"], 0)
        self.assertEqual(self.run_verifier(code, status=1), "0")
        self.assertFalse(path.exists())

    def test_early_errors(self):
        for code in (None, b"\xff", b"def run(", b"destination_passing_style = 'True'"):
            self.assertEqual(self.run_verifier(code), "0")

    def test_cli_and_trace_errors(self):
        for kwargs in (
            {"definition": "different"},
            {"solution": "different"},
            {"ids": ()},
            {"ids": ("a",)},
            {"ids": ("a", "a")},
            {"evaluation": None},
            {"evaluation": "FAILED"},
            {"status": 2},
        ):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(
                    self.run_verifier(b"def run(x, y): return x + y", **kwargs), "0"
                )


if __name__ == "__main__":
    unittest.main()
