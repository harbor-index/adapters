#!/usr/bin/env python3
"""Check every pinned published PvP config using the Harbor Python environment.

No native package installation in this interpreter is needed: only the pinned
upstream YAML include resolver is loaded from its file. This generates tasks and
checks configuration fidelity; it never starts Docker or calls a model.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import platform
import subprocess
import sys
import tomllib

import yaml
from harbor.models.task.config import TaskConfig

from codeclash.adapter import CodeClashAdapter
from codeclash.catalog import ARENAS
from codeclash.contract import UPSTREAM_COMMIT, config_digest, validate_task_config


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True, stderr=subprocess.PIPE
    ).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    native, output, report = (
        path.resolve() for path in (args.upstream_repo, args.output_dir, args.report)
    )
    if output.exists() or report.exists():
        parser.error("Use fresh --output-dir and --report paths to preserve evidence")
    package_root = Path(__file__).resolve().parents[1]
    package = package_root / "src/codeclash"
    loaded_adapter = Path(sys.modules[CodeClashAdapter.__module__].__file__).resolve()
    if loaded_adapter != package / "adapter.py":
        parser.error("Install this adapter checkout in the Harbor Python environment")
    if git(native, "rev-parse", "HEAD") != UPSTREAM_COMMIT:
        parser.error("The native checkout must match the adapter's pinned upstream")
    if git(
        native,
        "status",
        "--porcelain",
        "--",
        "configs",
        "codeclash/utils/yaml_utils.py",
    ):
        parser.error("Native configurations and the include resolver must be clean")
    resolver_path = native / "codeclash/utils/yaml_utils.py"
    spec = importlib.util.spec_from_file_location(
        "original_yaml_resolver", resolver_path
    )
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    source_hashes = {
        name: digest(package / name)
        for name in (
            "adapter.py",
            "catalog.json",
            "configuration.py",
            "contract.py",
            "main.py",
        )
    }
    rows = []
    for source in sorted((native / "configs/pvp").glob("*.yaml")):
        row = {
            "source_config": str(source.relative_to(native)),
            "source_sha256": digest(source),
        }
        try:
            expected = yaml.safe_load(
                original.resolve_includes(
                    source.read_text(), base_dir=native / "configs"
                )
            )
            paths = CodeClashAdapter(
                output / source.stem,
                config=[source],
                config_root=native / "configs",
                profile="benchmark",
            ).run()
            if len(paths) != 1:
                raise ValueError("Each published config must generate one arena task")
            task = paths[0]
            manifest_path = task / "environment/task-config.json"
            manifest = validate_task_config(json.loads(manifest_path.read_text()))
            generated = manifest["resolved_native_config"]
            if generated != expected:
                raise ValueError(
                    "Generated native config differs from original resolver"
                )
            if manifest["source_config_sha256"] != row["source_sha256"]:
                raise ValueError("Source configuration digest mismatch")
            if (
                manifest_path.read_bytes()
                != (task / "tests/task-config.json").read_bytes()
            ):
                raise ValueError("Controller and verifier configurations differ")
            raw = tomllib.loads((task / "task.toml").read_text())
            TaskConfig.model_validate(raw)
            identity = f"codeclash/{task.name}"
            if raw["task"]["name"] != identity:
                raise ValueError("Arena task identity changed")
            row.update(
                status="passed",
                task_identity=identity,
                original_config_sha256=config_digest(expected),
                generated_config_sha256=config_digest(generated),
            )
        except Exception as exc:
            row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        rows.append(row)
    counts = Counter(
        row["task_identity"].removeprefix("codeclash/")
        for row in rows
        if row["status"] == "passed"
    )
    expected_counts = {
        slug: 28
        for slug, arena in ARENAS.items()
        if arena["config_origin"] == "published_pvp"
    }
    unchanged = source_hashes == {
        name: digest(package / name) for name in source_hashes
    }
    passed = len(rows) == 168 and counts == expected_counts and unchanged
    result = {
        "schema_version": 1,
        "status": "passed" if passed else "failed",
        "scope": "Published PvP generation, original config fidelity and Harbor task parsing; not execution or parity",
        "upstream_commit": UPSTREAM_COMMIT,
        "counts": {
            "published_configs": len(rows),
            "passed_configs": sum(counts.values()),
            "by_arena": dict(counts),
        },
        "source_sha256": source_hashes,
        "source_unchanged_during_check": unchanged,
        "native_include_resolver_sha256": digest(resolver_path),
        "checker_sha256": digest(Path(__file__)),
        "execution": {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "python": platform.python_version(),
            "harbor": importlib.metadata.version("harbor"),
            "PyYAML": importlib.metadata.version("PyYAML"),
            "command": [
                sys.executable,
                str(Path(__file__).resolve()),
                "--upstream-repo",
                str(native),
                "--output-dir",
                str(output),
                "--report",
                str(report),
            ],
            "docker_calls": 0,
            "model_api_calls": 0,
        },
        "reproduction": {
            "working_directory": "Repository root",
            "prerequisites": "Install this adapter and Harbor in the Harbor environment; provide the clean pinned native checkout. Keep native CodeClash installed in a separate environment.",
            "command": "/path/to/harbor-venv/bin/python src/codeclash/scripts/check_published_configs.py --upstream-repo /path/to/CodeClash --output-dir /fresh/path/generated-configs --report /fresh/path/configuration-coverage.json",
        },
        "configurations": rows,
    }
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {"status": result["status"], **result["counts"], "report": str(report)}
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
