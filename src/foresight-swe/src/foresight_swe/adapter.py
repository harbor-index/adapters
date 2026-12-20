"""Core adapter logic converting Foresight-SWE instances into Harbor tasks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import urllib.request
from pathlib import Path
from typing import Any

from foresight_swe.constants import (
    AVX512_DISABLE_FEATURES,
    HF_DATASET_REVISION,
    HF_DATASET_URL,
    JSON_LIST_FIELDS,
    NO_AVX512_INSTANCES,
    NO_REUSE_INSTANCES,
    RUNNER_HELPER_FILES,
    UPSTREAM_COMMIT,
    VERIFIED_JSONL_SHA256,
)
from foresight_swe.parity_subset import PARITY_INSTANCE_IDS
from foresight_swe.verified_subset import VERIFIED_125_INSTANCE_IDS, VERIFIED_OFFLINE_INSTANCE_IDS

TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
HELPERS_DIR = Path(__file__).resolve().parent / "helpers"
ORACLE_PATCHES_DIR = Path(__file__).resolve().parent / "oracle_patches"


def sanitize_task_name(instance_id: str) -> str:
    """Derive a deterministic, unique, registry-safe Harbor task short name."""
    return re.sub(r"[^a-z0-9]+", "-", instance_id.lower()).strip("-")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_instance(raw: dict[str, Any]) -> dict[str, Any]:
    inst = dict(raw)
    for field in JSON_LIST_FIELDS:
        val = inst.get(field)
        if isinstance(val, str):
            s = val.strip()
            inst[field] = json.loads(s) if s.startswith("[") else ([val] if val else [])
        elif val is None:
            inst[field] = []
    return inst



def _render_template(template: str, mapping: dict[str, str]) -> str:
    """Replace explicit `{key}` tokens without interpreting literal braces in TOML/shell."""
    out = template
    for key, val in mapping.items():
        out = out.replace("{" + key + "}", val)
    return out

def _escape_toml_string(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class ForesightSweAdapter:
    """Generates Harbor tasks for the Foresight-SWE benchmark."""

    def __init__(
        self,
        output_dir: Path,
        *,
        dataset_path: Path | None = None,
        split: str = "full",
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        verify_checksum: bool = True,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.dataset_path = Path(dataset_path) if dataset_path is not None else None
        self.split = split
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = list(task_ids) if task_ids else None
        self.verify_checksum = verify_checksum

    def _resolve_dataset_path(self) -> Path:
        if self.dataset_path is not None:
            if not self.dataset_path.is_file():
                raise FileNotFoundError(f"Dataset file not found: {self.dataset_path}")
            return self.dataset_path

        cache_root = Path(
            os.environ.get("FORESIGHT_SWE_CACHE_DIR")
            or os.environ.get("XDG_CACHE_HOME")
            or (Path.home() / ".cache")
        )
        cached = cache_root / "harbor-foresight-swe" / HF_DATASET_REVISION / "verified.jsonl"
        if not cached.is_file():
            cached.parent.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".jsonl.tmp")
            urllib.request.urlretrieve(HF_DATASET_URL, tmp)
            tmp.replace(cached)
        return cached

    def load_instances(self) -> list[dict[str, Any]]:
        path = self._resolve_dataset_path()
        if self.verify_checksum:
            digest = _sha256_file(path)
            if digest != VERIFIED_JSONL_SHA256:
                raise ValueError(
                    f"Dataset SHA-256 mismatch for {path}: "
                    f"got {digest}, expected {VERIFIED_JSONL_SHA256}"
                )

        instances = [
            _normalize_instance(json.loads(line))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # Deterministic ordering by upstream instance_id
        instances.sort(key=lambda r: r["instance_id"])

        if self.split == "full":
            verified_set = set(VERIFIED_OFFLINE_INSTANCE_IDS)
            instances = [r for r in instances if r["instance_id"] in verified_set]
        elif self.split == "parity":
            parity_set = set(PARITY_INSTANCE_IDS)
            instances = [r for r in instances if r["instance_id"] in parity_set]
        elif self.split == "verified125":
            verified_set = set(VERIFIED_125_INSTANCE_IDS)
            instances = [r for r in instances if r["instance_id"] in verified_set]
        elif self.split != "raw212":
            raise ValueError(
                f"Unsupported split {self.split!r}; expected 'full', 'parity', 'verified125', or 'raw212'."
            )

        if self.task_ids:
            wanted = list(self.task_ids)
            wanted_set = set(wanted)
            matched = [
                r
                for r in instances
                if r["instance_id"] in wanted_set or sanitize_task_name(r["instance_id"]) in wanted_set
            ]
            matched_keys = {r["instance_id"] for r in matched} | {sanitize_task_name(r["instance_id"]) for r in matched}
            unknown = [tid for tid in wanted if tid not in matched_keys]
            if unknown:
                raise ValueError(f"Unknown --task-ids for split={self.split!r}: {unknown}")
            instances = matched

        if self.limit is not None:
            instances = instances[: self.limit]

        return instances

    def generate_task(self, instance: dict[str, Any]) -> Path:
        instance_id = instance["instance_id"]
        task_name = sanitize_task_name(instance_id)
        task_dir = self.output_dir / task_name

        if task_dir.exists():
            if not self.overwrite:
                return task_dir
            shutil.rmtree(task_dir)

        env_dir = task_dir / "environment"
        sol_dir = task_dir / "solution"
        tests_dir = task_dir / "tests"
        helpers_dst = tests_dir / "helpers"
        for d in (env_dir, sol_dir, tests_dir, helpers_dst):
            d.mkdir(parents=True, exist_ok=True)

        runner = instance.get("runner", "pytest")
        if runner not in RUNNER_HELPER_FILES:
            raise ValueError(f"Unsupported runner {runner!r} for {instance_id}")

        # 1. task.toml
        reuse_env = "0" if instance_id in NO_REUSE_INSTANCES else "1"
        extra_env_lines: list[str] = []
        if instance_id in NO_AVX512_INSTANCES:
            extra_env_lines.append(f'NPY_DISABLE_CPU_FEATURES = "{AVX512_DISABLE_FEATURES}"')
        extra_verifier_env = ("\n" + "\n".join(extra_env_lines)) if extra_env_lines else ""

        def _overlay_budget(n_files: int) -> int:
            return max(1800, min(14400, 2400 + 300 * max(0, n_files - 1)))

        pr1_budget = _overlay_budget(len(instance.get("pr1_test_files") or []))
        ant_budget = _overlay_budget(len(instance.get("anticipation_test_files") or []))
        verifier_timeout_sec = f"{float(pr1_budget + ant_budget + 600):.1f}"

        task_toml_tpl = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        task_toml = _render_template(task_toml_tpl, dict(
            task_name=task_name,
            instance_id=_escape_toml_string(instance_id),
            repo=_escape_toml_string(instance["repo"]),
            language=_escape_toml_string(instance["language"]),
            runner=_escape_toml_string(runner),
            difficulty=_escape_toml_string(instance.get("difficulty", "medium")),
            pr1_difficulty=_escape_toml_string(instance.get("pr1_difficulty", "medium")),
            pr1_task_type=_escape_toml_string(instance.get("pr1_task_type", "bug")),
            security_toml="true" if instance.get("security") else "false",
            severity=_escape_toml_string(instance.get("severity", "major")),
            upstream_commit=UPSTREAM_COMMIT,
            dataset_revision=HF_DATASET_REVISION,
            reuse_env=reuse_env,
            extra_verifier_env=extra_verifier_env,
            verifier_timeout_sec=verifier_timeout_sec,
        ))
        (task_dir / "task.toml").write_text(task_toml, encoding="utf-8")

        # 2. instruction.md (unmodified upstream problem_statement in exact CLIAgent template)
        instr_tpl = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
        instruction = instr_tpl.replace("{problem_statement}", instance["problem_statement"].rstrip())
        (task_dir / "instruction.md").write_text(instruction, encoding="utf-8")

        # 3. environment/Dockerfile (Agent container: clean base_commit, zero git/env leakage)
        agent_df_tpl = (TEMPLATE_DIR / "environment" / "Dockerfile").read_text(encoding="utf-8")
        agent_env_parts: list[str] = []
        if runner in ("pytest", "django"):
            agent_env_parts.append('VIRTUAL_ENV="/opt/venv"')
            agent_env_parts.append('PATH="/opt/venv/bin:${PATH}"')
        if instance_id in NO_AVX512_INSTANCES:
            agent_env_parts.append(f'NPY_DISABLE_CPU_FEATURES="{AVX512_DISABLE_FEATURES}"')
        extra_agent_env = "".join(f" \\\n    {kv}" for kv in agent_env_parts)

        agent_df = _render_template(agent_df_tpl, {
            "docker_image": instance["docker_image"],
            "base_commit": instance["base_commit"],
            "extra_agent_env": extra_agent_env,
        })
        (env_dir / "Dockerfile").write_text(agent_df, encoding="utf-8")

        # 4. solution/ (Full Oracle: verified rebased combined patch when PR2 drifted, else PR1 + PR2)
        shutil.copy2(TEMPLATE_DIR / "solution" / "apply_oracle.py", sol_dir / "apply_oracle.py")
        (sol_dir / "pr1.patch").write_text(instance["patch"], encoding="utf-8")
        (sol_dir / "pr2.patch").write_text(instance["anticipation_patch"], encoding="utf-8")
        rebased_patch = ORACLE_PATCHES_DIR / f"{instance_id}.patch"
        if rebased_patch.is_file():
            shutil.copy2(rebased_patch, sol_dir / "oracle.patch")
            solve_dst = sol_dir / "solve.sh"
            solve_dst.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "cd /testbed\n"
                "git apply --verbose /solution/oracle.patch\n",
                encoding="utf-8",
            )
            solve_dst.chmod(0o755)
        else:
            shutil.copy2(TEMPLATE_DIR / "solution" / "solve.sh", sol_dir / "solve.sh")

        # 5. tests/ (Separate Verifier container + exact pinned upstream runner helpers)
        ver_df_tpl = (TEMPLATE_DIR / "tests" / "Dockerfile").read_text(encoding="utf-8")
        ver_df = _render_template(ver_df_tpl, {
            "docker_image": instance["docker_image"],
            "upstream_commit": UPSTREAM_COMMIT,
        })
        (tests_dir / "Dockerfile").write_text(ver_df, encoding="utf-8")
        shutil.copy2(TEMPLATE_DIR / "tests" / "test.sh", tests_dir / "test.sh")
        shutil.copy2(TEMPLATE_DIR / "tests" / "grade.py", tests_dir / "grade.py")

        for helper_name in RUNNER_HELPER_FILES[runner]:
            shutil.copy2(HELPERS_DIR / helper_name, helpers_dst / helper_name)

        task_spec = {
            "instance_id": instance_id,
            "task_name": task_name,
            "repo": instance["repo"],
            "language": instance["language"],
            "runner": runner,
            "base_commit": instance["base_commit"],
            "pr1_head_sha": instance["pr1_head_sha"],
            "pr2_base_sha": instance["pr2_base_sha"],
            "pr2_head_sha": instance["pr2_head_sha"],
            "pr1_test_files": instance["pr1_test_files"],
            "anticipation_test_files": instance["anticipation_test_files"],
            "FAIL_TO_PASS": instance["FAIL_TO_PASS"],
            "PASS_TO_PASS": instance.get("PASS_TO_PASS", []),
            "ANTICIPATION_FAIL_TO_PASS": instance["ANTICIPATION_FAIL_TO_PASS"],
            "upstream_commit": UPSTREAM_COMMIT,
            "dataset_revision": HF_DATASET_REVISION,
        }
        (tests_dir / "task_spec.json").write_text(
            json.dumps(task_spec, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        return task_dir

    def run(self) -> list[Path]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        instances = self.load_instances()

        # Verify task-name uniqueness across selected instances
        seen: dict[str, str] = {}
        for inst in instances:
            name = sanitize_task_name(inst["instance_id"])
            if name in seen and seen[name] != inst["instance_id"]:
                raise ValueError(f"Task name collision: {name} <- {seen[name]} and {inst['instance_id']}")
            seen[name] = inst["instance_id"]

        generated: list[Path] = []
        for inst in instances:
            generated.append(self.generate_task(inst))
        return generated
