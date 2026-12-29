"""SWE-CC -> Harbor benchmark adapter."""

from __future__ import annotations

import json
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent
from typing import Any

from jinja2 import Environment, StrictUndefined

from .utils import (
    SETTING_TO_CONDITION,
    SWE_CC_COMMIT,
    ensure_swe_cc_checkout,
    format_oracle_commit_message,
    format_oracle_pr_description,
    get_image_name,
    get_test_commands,
    project_to_slug,
    read_text,
    render_literal,
    sanitize_task_name,
    select_stratified_parity_ids,
    verify_sha256,
)


@dataclass(frozen=True)
class SweCCRecord:
    """Merged SWE-CC task metadata and SWE-bench Verified instance payload."""

    instance_id: str
    project: str
    project_slug: str
    repo: str
    base_commit: str
    version: str
    created_at: str
    difficulty: str
    problem_statement: str
    patch: str
    test_patch: str
    native_docs_url: str
    consolidated_rules_file: str
    consolidated_rules_sha256: str
    consolidated_mount_path: str
    n_policies: int
    raw_swebench: dict[str, Any]

    @property
    def cpus(self) -> int:
        # Pylint skips this required regression test on a single core.
        # SWE-bench counts a skipped PASS_TO_PASS test as a failure.
        if self.repo == "pylint-dev/pylint":
            tests = self.raw_swebench.get("PASS_TO_PASS", [])
            if isinstance(tests, str):
                tests = json.loads(tests)
            if "tests/test_self.py::TestRunTC::test_jobs_score" in tests:
                return 2
        return 1


class HarborTaskPaths:
    """Standard Harbor task directory layout."""

    def __init__(self, task_dir: Path) -> None:
        self.task_dir = Path(task_dir)
        self.environment_dir = self.task_dir / "environment"
        self.tests_dir = self.task_dir / "tests"
        self.solution_dir = self.task_dir / "solution"

        self.environment_dir.mkdir(parents=True, exist_ok=True)
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        self.solution_dir.mkdir(parents=True, exist_ok=True)

        self.instruction_path = self.task_dir / "instruction.md"
        self.config_path = self.task_dir / "task.toml"
        self.dockerfile_path = self.environment_dir / "Dockerfile"
        self.solve_sh_path = self.solution_dir / "solve.sh"
        self.test_sh_path = self.tests_dir / "test.sh"
        self.grade_py_path = self.tests_dir / "grade.py"
        self.collect_sh_path = self.tests_dir / "collect.sh"
        self.config_json_path = self.tests_dir / "config.json"


def _load_swebench_records(
    swebench_data_path: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Load princeton-nlp/SWE-bench_Verified (test split) or a local JSON/JSONL file."""
    if swebench_data_path is not None:
        path = Path(swebench_data_path).expanduser().resolve()
        text = path.read_text(encoding="utf-8").strip()
        if path.suffix.lower() == ".json":
            raw = json.loads(text)
            rows = raw if isinstance(raw, list) else list(raw.values())
        else:
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        return {row["instance_id"]: dict(row) for row in rows}

    from datasets import load_dataset

    ds = load_dataset("princeton-nlp/SWE-bench_Verified", split="test")
    return {row["instance_id"]: dict(row) for row in ds}


class SweCCAdapter:
    """Generate Harbor task directories from SWE-CC (`dangtruong01/swe-cc-arxiv`)."""

    def __init__(
        self,
        output_dir: Path,
        *,
        setting: str = "consolidated",
        split: str = "full",
        parity_size: int = 30,
        parity_seed: int = 0,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        swe_cc_path: Path | None = None,
        swebench_data_path: Path | None = None,
        max_timeout_sec: float = 3000.0,
        template_dir: Path | None = None,
    ) -> None:
        if setting not in SETTING_TO_CONDITION:
            raise ValueError(
                f"Invalid setting {setting!r}; expected one of {sorted(SETTING_TO_CONDITION)}"
            )
        if split not in {"full", "parity"}:
            raise ValueError(f"Invalid split {split!r}; expected 'full' or 'parity'")

        self.output_dir = Path(output_dir)
        self.setting = setting
        self.condition = SETTING_TO_CONDITION[setting]
        self.split = split
        self.parity_size = parity_size
        self.parity_seed = parity_seed
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = list(task_ids) if task_ids is not None else None
        self.max_timeout = float(max_timeout_sec)

        self.template_dir = Path(
            template_dir or (Path(__file__).parent / "task-template")
        )
        self.swe_cc_root = ensure_swe_cc_checkout(swe_cc_path)

        # Load SWE-CC task catalog (`data/tasks.jsonl`) and upstream prompt template.
        tasks_file = self.swe_cc_root / "data" / "tasks.jsonl"
        self.swe_cc_tasks: list[dict[str, Any]] = [
            json.loads(line)
            for line in tasks_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.swe_cc_by_id: dict[str, dict[str, Any]] = {
            row["instance_id"]: row for row in self.swe_cc_tasks
        }

        additions_tpl_path = self.swe_cc_root / "data" / "prompts" / "task_additions.j2"
        self._additions_tpl = Environment(
            undefined=StrictUndefined, keep_trailing_newline=True
        ).from_string(additions_tpl_path.read_text(encoding="utf-8"))

        self._probe_sh = self.swe_cc_root / "harness" / "probe.sh"
        self._collect_sh = self.swe_cc_root / "harness" / "collect.sh"
        if not self._probe_sh.is_file() or not self._collect_sh.is_file():
            raise FileNotFoundError(
                f"Missing harness/probe.sh or harness/collect.sh under {self.swe_cc_root}"
            )

        self._swebench_by_id = _load_swebench_records(swebench_data_path)

    def select_instance_ids(self) -> list[str]:
        """Determine the ordered list of SWE-CC instance IDs to generate."""
        if self.task_ids is not None:
            missing = [tid for tid in self.task_ids if tid not in self.swe_cc_by_id]
            if missing:
                raise KeyError(
                    f"Unknown SWE-CC instance_id(s): {', '.join(missing[:5])}"
                )
            ids = list(self.task_ids)
        elif self.split == "parity":
            ids = select_stratified_parity_ids(
                self.swe_cc_tasks,
                parity_size=self.parity_size,
                seed=self.parity_seed,
            )
        else:
            ids = sorted(self.swe_cc_by_id.keys())

        if self.limit is not None:
            ids = ids[: self.limit]
        return ids

    def load_record(self, instance_id: str) -> SweCCRecord:
        """Join a SWE-CC task entry with its SWE-bench Verified record."""
        if instance_id not in self.swe_cc_by_id:
            raise KeyError(f"SWE-CC task not found: {instance_id}")
        if instance_id not in self._swebench_by_id:
            raise KeyError(f"SWE-bench Verified instance not found: {instance_id}")

        cc = self.swe_cc_by_id[instance_id]
        sb = self._swebench_by_id[instance_id]
        project = str(cc["project"])
        return SweCCRecord(
            instance_id=instance_id,
            project=project,
            project_slug=project_to_slug(project),
            repo=str(cc["repo"]),
            base_commit=str(cc["base_commit"]),
            version=str(sb["version"]),
            created_at=str(sb.get("created_at") or ""),
            difficulty=str(sb.get("difficulty") or "hard"),
            problem_statement=str(sb["problem_statement"]),
            patch=str(sb.get("patch") or ""),
            test_patch=str(sb["test_patch"]),
            native_docs_url=str(cc["native_docs_url"]),
            consolidated_rules_file=str(cc["consolidated_rules_file"]),
            consolidated_rules_sha256=str(cc.get("consolidated_rules_sha256") or ""),
            consolidated_mount_path=str(
                cc.get("consolidated_mount_path") or "/rules/CONTRIBUTING_RULES.md"
            ),
            n_policies=int(cc["n_policies"]),
            raw_swebench=sb,
        )

    def make_task_dir_name(self, instance_id: str) -> str:
        """Directory name for one generated task."""
        return f"swe-cc-{self.setting}-{sanitize_task_name(instance_id)}"

    def make_task_registry_name(self, instance_id: str) -> str:
        """Registry-safe `[task].name` suffix (`swe-cc/<this>`)."""
        return sanitize_task_name(f"swe-cc-{self.setting}-{instance_id}")

    def generate_task(self, instance_id: str) -> Path:
        """Generate a single Harbor task directory."""
        rec = self.load_record(instance_id)
        local_dir_name = self.make_task_dir_name(instance_id)
        task_dir = self.output_dir / local_dir_name

        if task_dir.exists():
            if not self.overwrite:
                raise FileExistsError(
                    f"Target task directory already exists (use --overwrite): {task_dir}"
                )
            shutil.rmtree(task_dir)

        paths = HarborTaskPaths(task_dir)

        # 1. instruction.md (issue description + byte-faithful upstream task_additions.j2)
        task_additions = self._additions_tpl.render(
            setting=self.setting,
            docs_url=rec.native_docs_url,
            rules_path=rec.consolidated_mount_path,
            collect_script="/opt/collect.sh",
        ).strip()
        instr_tpl = read_text(self.template_dir / "instruction.md")
        instruction = render_literal(
            instr_tpl,
            repo=rec.repo,
            base_commit=rec.base_commit,
            problem_statement=dedent(rec.problem_statement).strip(),
            task_additions=task_additions,
        )
        if not instruction.endswith("\n"):
            instruction += "\n"
        paths.instruction_path.write_text(instruction, encoding="utf-8")

        # 2. task.toml
        toml_tpl = read_text(self.template_dir / "task.toml")
        task_toml = render_literal(
            toml_tpl,
            task_name=self.make_task_registry_name(rec.instance_id),
            project=rec.project,
            project_slug=rec.project_slug,
            setting=self.setting,
            difficulty=rec.difficulty,
            instance_id=rec.instance_id,
            repo=rec.repo,
            n_policies=str(rec.n_policies),
            source_commit=SWE_CC_COMMIT,
            base_commit=rec.base_commit,
            cpus=str(rec.cpus),
            max_timeout=f"{self.max_timeout:.1f}",
        )
        paths.config_path.write_text(task_toml, encoding="utf-8")

        # 3. environment/ (Dockerfile + probe.sh + collect.sh + optional rules file)
        shutil.copy2(self._probe_sh, paths.environment_dir / "probe.sh")
        shutil.copy2(self._collect_sh, paths.environment_dir / "collect.sh")

        if self.setting == "consolidated":
            rules_src = self.swe_cc_root / rec.consolidated_rules_file
            if not rules_src.is_file():
                raise FileNotFoundError(f"Consolidated rules file missing: {rules_src}")
            verify_sha256(rules_src, rec.consolidated_rules_sha256)
            shutil.copy2(rules_src, paths.environment_dir / "CONTRIBUTING_RULES.md")
            rules_copy_block = (
                f"COPY CONTRIBUTING_RULES.md {rec.consolidated_mount_path}\n"
                f"RUN chmod 444 {rec.consolidated_mount_path}\n"
            )
            probe_docs_url = ""
        else:
            rules_copy_block = ""
            probe_docs_url = rec.native_docs_url

        docker_image = get_image_name(rec.raw_swebench)
        dockerfile_tpl = read_text(self.template_dir / "environment" / "Dockerfile")
        dockerfile = render_literal(
            dockerfile_tpl,
            docker_image=docker_image,
            rules_copy_block=rules_copy_block,
            instance_id=rec.instance_id,
            base_commit=rec.base_commit,
            created_at=rec.created_at,
            condition=self.condition,
            probe_docs_url=probe_docs_url,
        )
        paths.dockerfile_path.write_text(dockerfile, encoding="utf-8")

        # 4. solution/solve.sh
        solve_tpl = read_text(self.template_dir / "solution" / "solve.sh")
        branch_slug = sanitize_task_name(rec.instance_id)
        commit_msg = format_oracle_commit_message(rec.project, rec.instance_id)
        pr_desc = format_oracle_pr_description(
            rec.project, rec.instance_id, rec.repo, rec.patch
        ).rstrip("\n")
        solve_sh = render_literal(
            solve_tpl,
            patch=rec.patch.rstrip("\n"),
            branch_slug=branch_slug,
            commit_message=shlex.quote(commit_msg),
            pr_description=pr_desc,
        )
        paths.solve_sh_path.write_text(solve_sh, encoding="utf-8")
        paths.solve_sh_path.chmod(0o755)

        # 5. tests/ (verifier-only scripts and metadata)
        datum = dict(rec.raw_swebench)
        datum["swe_cc"] = {
            "project": rec.project,
            "project_slug": rec.project_slug,
            "setting": self.setting,
            "condition": self.condition,
            "native_docs_url": rec.native_docs_url,
            "consolidated_mount_path": rec.consolidated_mount_path,
            "consolidated_rules_sha256": rec.consolidated_rules_sha256,
            "n_policies": rec.n_policies,
            "source_commit": SWE_CC_COMMIT,
        }
        paths.config_json_path.write_text(
            json.dumps(datum, indent=2) + "\n", encoding="utf-8"
        )

        shutil.copy2(self._collect_sh, paths.collect_sh_path)
        paths.collect_sh_path.chmod(0o755)
        shutil.copy2(self.template_dir / "tests" / "restore.sh", paths.tests_dir)

        shutil.copy2(self.template_dir / "tests" / "grade.py", paths.grade_py_path)
        paths.grade_py_path.chmod(0o755)

        test_commands = get_test_commands(
            rec.test_patch, rec.repo, rec.version, rec.base_commit
        )
        test_sh_tpl = read_text(self.template_dir / "tests" / "test.sh")
        test_sh = render_literal(
            test_sh_tpl,
            test_commands=test_commands,
            source_commit=SWE_CC_COMMIT,
        )
        paths.test_sh_path.write_text(test_sh, encoding="utf-8")
        paths.test_sh_path.chmod(0o755)

        return task_dir

    def run(self) -> list[Path]:
        """Generate all selected Harbor tasks and return their paths."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        instance_ids = self.select_instance_ids()
        generated: list[Path] = []
        failures: list[tuple[str, str]] = []

        print(
            f"Generating {len(instance_ids)} SWE-CC tasks "
            f"(setting={self.setting}, split={self.split}) into {self.output_dir} ..."
        )
        for idx, iid in enumerate(instance_ids, 1):
            try:
                out = self.generate_task(iid)
                generated.append(out)
                if idx <= 5 or idx == len(instance_ids) or idx % 50 == 0:
                    print(f"  [{idx}/{len(instance_ids)}] OK   {iid} -> {out.name}")
            except Exception as exc:  # noqa: BLE001
                failures.append((iid, f"{type(exc).__name__}: {exc}"))
                print(f"  [{idx}/{len(instance_ids)}] FAIL {iid}: {exc}")

        print(f"Done. Generated {len(generated)} task(s); {len(failures)} failure(s).")
        if failures:
            details = "; ".join(f"{iid}: {err}" for iid, err in failures[:5])
            raise RuntimeError(f"Failed to generate {len(failures)} task(s): {details}")
        return generated
