"""Probe a prepared Linux runtime: initialize, negative check, reference, positive check.

This mutates the guest task state. Restore a clean baseline before invoking it.
Results are component-validation evidence, not Harbor VM or parity scores.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import traceback
from pathlib import Path

import yaml

from .adapter import (
    DELTACHAT_INITIALIZER,
    ORACLE_SUPPORT,
    TEMPLATE,
    UPSTREAM_REVISION,
    OSOmniAdapter,
    git_bytes,
    split_task_inputs,
)


def probe_task(
    task_dir, source_dir, output_dir, runtime_url, runtime_token_env, reference_timeout
):
    task_dir, output_dir = Path(task_dir).resolve(), Path(output_dir).resolve()
    if output_dir.exists():
        raise FileExistsError(f"Use a fresh evidence directory: {output_dir}")
    provenance = json.loads((task_dir / "tests/provenance.json").read_text())
    if provenance["revision"] != UPSTREAM_REVISION:
        raise ValueError("Generated task revision differs from adapter pin")
    repo = OSOmniAdapter(output_dir, source_dir=source_dir)._source()
    original = git_bytes(repo, "show", f"{UPSTREAM_REVISION}:{provenance['task_path']}")
    if (task_dir / "tests/task.yaml").read_bytes() != original:
        raise ValueError("Generated task spec differs from the original pinned task")
    reference = task_dir / "solution/reference.py"
    if not reference.is_file():
        raise ValueError("No reference.py exists for this task")
    raw = yaml.safe_load(original)
    public, _ = split_task_inputs(raw)
    output_dir.mkdir(parents=True)
    report = {
        "task_id": raw["task_id"],
        "upstream_revision": UPSTREAM_REVISION,
        "validation_scope": "prepared_runtime_component_probe",
        "harbor_trial_verified": False,
        "parity_experiment": False,
        "status": "ERROR",
    }
    bridge = str(TEMPLATE / "environment")
    old_path = sys.path[:]
    try:
        with tempfile.TemporaryDirectory(prefix="os-omni-probe-") as tmp:
            source = Path(tmp)
            with tarfile.open(
                fileobj=io.BytesIO(git_bytes(repo, "archive", UPSTREAM_REVISION))
            ) as archive:
                archive.extractall(source, filter="data")
            # Mirror the generated image's repair for the missing v1 seed script.
            if (public.get("init") or {}).get(
                "initializer_id"
            ) == DELTACHAT_INITIALIZER:
                shutil.copyfile(
                    ORACLE_SUPPORT / "deltachat_guest_seed.py",
                    source / "initializers/linux/deltachat_guest_seed.py",
                )
            sys.path[:0] = [str(TEMPLATE / "tests"), bridge, str(source)]
            from common import (
                initializer_context,
                task_object,
                use_local_comparison_fixture,
            )
            from core.init import InitStatus, load_initializer
            from platforms.linux.runners.evaluation import run_task_evaluation
            from platforms.linux.runtime_env.controller import LinuxRuntimeController
            from reward import classify_evaluation

            task = task_object(raw, source / provenance["task_path"])
            use_local_comparison_fixture(task, task_dir / "tests")
            token = os.environ.get(runtime_token_env, "linuxbench-runtime-token")
            client = LinuxRuntimeController(
                runtime_url=runtime_url, token=token, timeout=30.0
            )
            health = client.health()
            if health.get("status") != "HEALTHY" or not health.get("pyautogui"):
                raise RuntimeError(
                    f"Runtime is not ready for GUI interaction: {health}"
                )
            report["runtime_health"] = health
            # Same keymap correction as the container's bootstrap and upstream QEMU runner.
            result = client.run_bash_script(
                "DISPLAY=:0 xmodmap -e 'keycode 94 =' -e 'keycode 187 =' -e 'keycode 188 ='",
                timeout=20,
            )
            if int(result.get("returncode", result.get("return_code", -1))) != 0:
                raise RuntimeError(f"Keymap correction failed: {result}")
            if task.init:
                setup_task = task_object(public, source / provenance["task_path"])
                result = load_initializer(setup_task.init.initializer_id).initialize(
                    initializer_context(setup_task, client, output_dir)
                )
                report["initialization"] = {
                    "status": result.status.value,
                    "message": result.message,
                }
                if result.status != InitStatus.PASS:
                    raise RuntimeError(f"Initializer failed: {result.message}")

            def evaluate(label):
                observation = client.observe(include_ui_tree=False)
                if not observation.screenshot_data or (
                    observation.width,
                    observation.height,
                ) != (1920, 1080):
                    raise RuntimeError(
                        "Expected a non-empty 1920x1080 guest screenshot"
                    )
                (output_dir / f"{label}.png").write_bytes(observation.screenshot_data)
                result = run_task_evaluation(
                    task=task,
                    controller=client,
                    final_observation=observation,
                    model_id="reference-probe",
                    run_dir=output_dir,
                )
                if result is None:
                    raise RuntimeError("No upstream evaluation result")
                summary = classify_evaluation(result.summary)
                report[label] = summary
                (output_dir / f"{label}.json").write_text(
                    json.dumps(summary, indent=2, default=str) + "\n"
                )
                return summary["status"]

            if evaluate("negative") != "FAIL":
                raise RuntimeError(
                    "The initial state must fail the verifier before testing a reference"
                )
            env = os.environ.copy()
            env["OS_OMNI_RUNTIME_URL"] = runtime_url
            env["OS_OMNI_RUNTIME_TOKEN"] = token
            env["PYTHONPATH"] = os.pathsep.join([bridge, str(source)])
            with (output_dir / "reference.log").open("w") as log:
                result = subprocess.run(
                    [sys.executable, str(reference)],
                    check=False,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=reference_timeout,
                )
            report["reference_exit_code"] = result.returncode
            if result.returncode != 0:
                raise RuntimeError("Reference script failed; see reference.log")
            if evaluate("positive") != "PASS":
                raise RuntimeError("Reference did not pass the original verifier")
            report["status"] = "PASS"
    except Exception:
        report["error"] = traceback.format_exc()
        raise
    finally:
        sys.path[:] = old_path
        (output_dir / "probe.json").write_text(
            json.dumps(report, indent=2, default=str) + "\n"
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-dir", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--runtime-url",
        default=os.getenv("OS_OMNI_RUNTIME_URL", "http://127.0.0.1:15000"),
    )
    parser.add_argument("--runtime-token-env", default="OS_OMNI_RUNTIME_TOKEN")
    parser.add_argument("--reference-timeout", type=int, default=180)
    args = parser.parse_args()
    if args.reference_timeout <= 0:
        parser.error("--reference-timeout must be positive")
    result = probe_task(**vars(args))
    print(f"{result['task_id']}: negative=FAIL, reference=PASS (component probe only)")


if __name__ == "__main__":
    main()
