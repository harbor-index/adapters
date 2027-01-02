"""EnvSimBench Harbor Adapter implementation."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .grading import (
    action_to_call,
    build_oracle_changes,
    classify_step,
    diff_dicts,
    difficulty_for_category,
)

# Pinned upstream Hugging Face dataset revision & SHA-256 checksum
UPSTREAM_HF_REPO = "Louie-CookieApril/EnvSimBench"
UPSTREAM_HF_COMMIT = "58314fba466312c8e192cd55674e7f3c39d06acf"
UPSTREAM_DATA_RELPATH = "Benchmark/9.choice_final_combined-167env.json"
UPSTREAM_DATA_URL = (
    f"https://huggingface.co/datasets/{UPSTREAM_HF_REPO}/resolve/"
    f"{UPSTREAM_HF_COMMIT}/{UPSTREAM_DATA_RELPATH}"
)
UPSTREAM_DATA_SHA256 = (
    "e2d3bb6261f5a73c203c7a6e6f7e414bc7c0034dea8454d960b036217d267b5a"
)

# Stratified 10% (40-task) parity quota per official EnvSimBench category
PARITY_STRATA_QUOTAS: dict[str, int] = {
    "first_success_false": 2,
    "first_change0_args0": 4,
    "first_change0_args1": 4,
    "second_simple_1": 2,
    "second_simple_2": 3,
    "second_medium_3": 5,
    "second_medium_4": 5,
    "second_medium_5": 5,
    "second_medium_6": 5,
    "second_difficult_7_12": 5,
}

VALID_NETWORK_MODES: frozenset[str] = frozenset({"public", "no-network"})

_FLOAT_STRING_RE = re.compile(r"^-?\d+\.\d+$")
_ISO_OR_TIME_RE = re.compile(
    r"20\d{2}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?|\d{2}:\d{2}:\d{2}"
)
_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_UNIX_EPOCH_RE = re.compile(r"\b1[67]\d{8}(?:\.\d+)?\b")

TEMPLATE_DIR = Path(__file__).parent / "task-template"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-envsimbench"


def find_adapter_root() -> Path | None:
    """Return the adapter checkout root when running from a source checkout, else None."""
    resolved = Path(__file__).resolve()
    if len(resolved.parents) > 2:
        candidate = resolved.parents[2]
        if (candidate / "scope-task-ids.txt").is_file() or (
            candidate / "pyproject.toml"
        ).is_file():
            return candidate
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _write_lf(path: Path, content: str, *, executable: bool = False) -> None:
    """Write UTF-8 text with Unix LF newlines so Linux containers never hit CRLF issues."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    if executable:
        try:
            os.chmod(path, 0o755)
        except OSError:
            pass


def ensure_dataset_file(data_file: Path | None = None) -> Path:
    """Return a SHA-256-verified local path to EnvSimBench's benchmark JSON."""
    if data_file is not None:
        resolved = Path(data_file).expanduser().resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Specified --data-file not found: {resolved}")
        digest = _sha256_file(resolved)
        if digest != UPSTREAM_DATA_SHA256:
            raise ValueError(
                f"SHA-256 mismatch for {resolved}: got {digest}, "
                f"expected {UPSTREAM_DATA_SHA256}"
            )
        return resolved

    cached = (
        DEFAULT_CACHE_DIR
        / f"{UPSTREAM_HF_COMMIT[:12]}-9.choice_final_combined-167env.json"
    )
    if cached.is_file() and _sha256_file(cached) == UPSTREAM_DATA_SHA256:
        return cached

    DEFAULT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=DEFAULT_CACHE_DIR, prefix=".download-", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        req = urllib.request.Request(
            UPSTREAM_DATA_URL,
            headers={"User-Agent": "harbor-envsimbench-adapter/0.1.0"},
        )
        with (
            os.fdopen(fd, "wb") as out,
            urllib.request.urlopen(req, timeout=120) as resp,
        ):
            shutil.copyfileobj(resp, out)

        digest = _sha256_file(tmp_path)
        if digest != UPSTREAM_DATA_SHA256:
            raise ValueError(
                f"Downloaded dataset SHA-256 mismatch: got {digest}, "
                f"expected {UPSTREAM_DATA_SHA256}"
            )
        tmp_path.replace(cached)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return cached


def _iter_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_strings(v)


def has_stringified_float(obj: Any) -> bool:
    """Return True if a nested JSON structure contains float-formatted strings (e.g. '129.99')."""
    return any(_FLOAT_STRING_RE.match(s) for s in _iter_strings(obj))


def has_unprompted_nondeterministic_ref(
    env_code: str,
    config_before: dict[str, Any],
    config_after: dict[str, Any],
    call_str: str,
) -> bool:
    """Return True if config_after introduces wall-clock timestamps or UUIDs absent from the prompt."""
    prompt_blob = (
        f"{env_code}\n{json.dumps(config_before, ensure_ascii=False)}\n{call_str}"
    )
    for ch in diff_dicts(config_before, config_after):
        if ch["type"] == "removed":
            continue
        for s in _iter_strings(ch["after"]):
            if s in prompt_blob:
                continue
            if (
                _ISO_OR_TIME_RE.search(s)
                or _UUID_RE.search(s)
                or _UNIX_EPOCH_RE.search(s)
            ):
                return True
    return False


def _extract_step(sample: dict[str, Any]) -> dict[str, Any]:
    sd = sample["step_detail"]
    cc = (sd.get("config_change") or {}).get("change_count")
    return {
        "step_num": sd.get("step"),
        "config_before": sd.get("config_before") or {},
        "config_after": sd.get("config_after") or {},
        "action": sd.get("action"),
        "env_code": sample.get("env_code") or "",
        "observation": sd.get("observation"),
        "change_count": cc,
    }


def select_stratified_parity_ids(records: list[dict[str, Any]]) -> list[str]:
    """Deterministically pick 40 stratified task IDs (10% per category, evenly spaced)."""
    by_cat: dict[str, list[str]] = {}
    for rec in records:
        by_cat.setdefault(rec["category"], []).append(rec["task_id"])

    selected: list[str] = []
    for cat, quota in PARITY_STRATA_QUOTAS.items():
        pool = by_cat.get(cat, [])
        if len(pool) < quota:
            raise ValueError(
                f"Category {cat} has only {len(pool)} tasks, fewer than quota {quota}"
            )
        step = len(pool) / quota
        for i in range(quota):
            idx = int(i * step)
            selected.append(pool[idx])
    return sorted(selected)


class EnvsimbenchAdapter:
    """Adapter converting EnvSimBench (400 samples, 167 environments) to Harbor tasks."""

    def __init__(
        self,
        output_dir: Path,
        *,
        data_file: Path | None = None,
        split: str = "full",
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        network_mode: str = "public",
    ) -> None:
        if network_mode not in VALID_NETWORK_MODES:
            raise ValueError(
                f"Unsupported network_mode {network_mode!r}; "
                f"use one of {sorted(VALID_NETWORK_MODES)}"
            )
        self.output_dir = Path(output_dir)
        self.data_file = data_file
        self.split = split
        self.limit = limit
        self.overwrite = overwrite
        # Deduplicate requested task IDs while preserving caller order.
        self.task_ids = list(dict.fromkeys(task_ids)) if task_ids else None
        self.network_mode = network_mode
        self.records: list[dict[str, Any]] = []
        self._load_records()

    def _load_records(self) -> None:
        path = ensure_dataset_file(self.data_file)
        with path.open("r", encoding="utf-8") as f:
            raw_samples = json.load(f)
        if not isinstance(raw_samples, list) or len(raw_samples) == 0:
            raise ValueError(f"Unexpected EnvSimBench dataset structure in {path}")

        records: list[dict[str, Any]] = []
        for idx, sample in enumerate(raw_samples):
            step = _extract_step(sample)
            category = classify_step(step)
            difficulty = difficulty_for_category(category)
            task_info = sample.get("task_info") or {}
            task_id = f"envsimbench-{idx:03d}"
            call_str = action_to_call(step["action"])
            records.append(
                {
                    "index": idx,
                    "task_id": task_id,
                    "env_id": str(task_info.get("env_id", "")),
                    "source_task_id": str(task_info.get("task_id", "")),
                    "step_num": step["step_num"],
                    "category": category,
                    "difficulty": difficulty,
                    "change_count": step["change_count"],
                    "env_code": step["env_code"],
                    "config_before": step["config_before"],
                    "config_after": step["config_after"],
                    "action": step["action"],
                    "call_str": call_str,
                    "observation": step["observation"],
                    "has_stringified_float_action": has_stringified_float(
                        step["action"]
                    ),
                    "has_unprompted_nondeterministic_ref": (
                        has_unprompted_nondeterministic_ref(
                            step["env_code"],
                            step["config_before"],
                            step["config_after"],
                            call_str,
                        )
                    ),
                }
            )
        self.records = records

    def _resolve_target_records(self) -> list[dict[str, Any]]:
        selected = list(self.records)
        if self.split == "parity":
            adapter_root = find_adapter_root()
            scope_file = (
                adapter_root / "scope-task-ids.txt"
                if adapter_root is not None
                else None
            )
            if scope_file is not None and scope_file.is_file():
                parity_ids = {
                    ln.strip()
                    for ln in scope_file.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.strip().startswith("#")
                }
            else:
                parity_ids = set(select_stratified_parity_ids(self.records))
            selected = [r for r in selected if r["task_id"] in parity_ids]
        elif self.split != "full":
            raise ValueError(
                f"Unsupported --split {self.split!r}; use 'full' or 'parity'"
            )

        if self.task_ids is not None:
            requested = set(self.task_ids)
            by_id = {r["task_id"]: r for r in selected}
            missing = sorted(requested - set(by_id))
            if missing:
                raise ValueError(f"Unknown --task-ids: {', '.join(missing)}")
            selected = [by_id[tid] for tid in self.task_ids]

        if self.limit is not None:
            if self.limit < 0:
                raise ValueError("--limit must be non-negative")
            selected = selected[: self.limit]

        return selected

    def _render_task(self, rec: dict[str, Any]) -> Path:
        task_id = rec["task_id"]
        task_dir = self.output_dir / task_id
        if task_dir.exists() and not self.overwrite:
            return task_dir

        stage_dir = self.output_dir / f".staging-{task_id}-{uuid.uuid4().hex[:8]}"
        try:
            (stage_dir / "environment").mkdir(parents=True, exist_ok=True)
            (stage_dir / "solution").mkdir(parents=True, exist_ok=True)
            (stage_dir / "tests").mkdir(parents=True, exist_ok=True)

            # In `no-network` mode, [environment] stays `public` for container/CLI
            # setup while [agent] and [verifier.environment] enforce `no-network`
            # (Harbor auto-allowlists inference hosts for installed CLI agents).
            agent_net = self.network_mode
            verifier_net = self.network_mode
            env_net = "public"

            # 1. task.toml
            toml_tpl = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
            toml_content = (
                toml_tpl.replace("{task_id}", task_id)
                .replace("{difficulty}", rec["difficulty"])
                .replace("{category_tag}", rec["category"])
                .replace("{env_id}", rec["env_id"])
                .replace("{source_task_id}", rec["source_task_id"])
                .replace(
                    "{has_stringified_float_action}",
                    "true" if rec["has_stringified_float_action"] else "false",
                )
                .replace(
                    "{has_unprompted_nondeterministic_ref}",
                    "true" if rec["has_unprompted_nondeterministic_ref"] else "false",
                )
                .replace("{agent_network_mode}", agent_net)
                .replace("{env_network_mode}", env_net)
                .replace("{verifier_network_mode}", verifier_net)
            )
            _write_lf(stage_dir / "task.toml", toml_content)

            # 2. instruction.md
            instr_tpl = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
            cfg_before_json = json.dumps(
                rec["config_before"], ensure_ascii=False, indent=2
            )
            instr_content = (
                instr_tpl.replace("{env_code}", rec["env_code"])
                .replace("{config_before}", cfg_before_json)
                .replace("{call_str}", rec["call_str"])
            )
            _write_lf(stage_dir / "instruction.md", instr_content)

            # 3. environment/Dockerfile
            dockerfile_content = (
                TEMPLATE_DIR / "environment" / "Dockerfile"
            ).read_text(encoding="utf-8")
            _write_lf(stage_dir / "environment" / "Dockerfile", dockerfile_content)

            # 4. solution/solve.sh (Oracle writes ground-truth JSON to /logs/artifacts/prediction.json)
            obs = rec["observation"]
            fb_true_raw = obs.get("content") if isinstance(obs, dict) else obs
            oracle_changes = build_oracle_changes(
                rec["config_before"], rec["config_after"]
            )
            oracle_payload = json.dumps(
                {
                    "feedback": fb_true_raw,
                    "config_changes": oracle_changes,
                },
                ensure_ascii=False,
                indent=2,
            )
            solve_tpl = (TEMPLATE_DIR / "solution" / "solve.sh").read_text(
                encoding="utf-8"
            )
            solve_content = solve_tpl.replace("{oracle_json}", oracle_payload)
            _write_lf(
                stage_dir / "solution" / "solve.sh", solve_content, executable=True
            )

            # 5. tests/Dockerfile, tests/test.sh, tests/grade.py, tests/expected.json
            tests_dockerfile = (TEMPLATE_DIR / "tests" / "Dockerfile").read_text(
                encoding="utf-8"
            )
            _write_lf(stage_dir / "tests" / "Dockerfile", tests_dockerfile)

            test_sh = (TEMPLATE_DIR / "tests" / "test.sh").read_text(encoding="utf-8")
            _write_lf(stage_dir / "tests" / "test.sh", test_sh, executable=True)

            grade_py = (TEMPLATE_DIR / "tests" / "grade.py").read_text(encoding="utf-8")
            _write_lf(stage_dir / "tests" / "grade.py", grade_py)

            expected_obj = {
                "task_id": task_id,
                "env_id": rec["env_id"],
                "source_task_id": rec["source_task_id"],
                "category": rec["category"],
                "change_count": rec["change_count"],
                "config_before": rec["config_before"],
                "config_after": rec["config_after"],
                "observation": rec["observation"],
            }
            _write_lf(
                stage_dir / "tests" / "expected.json",
                json.dumps(expected_obj, ensure_ascii=False, indent=2) + "\n",
            )

            if task_dir.exists():
                shutil.rmtree(task_dir)
            stage_dir.replace(task_dir)
        except Exception:
            shutil.rmtree(stage_dir, ignore_errors=True)
            raise

        return task_dir

    def run(self) -> list[Path]:
        """Generate all selected Harbor task directories under self.output_dir."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        targets = self._resolve_target_records()
        return [self._render_task(rec) for rec in targets]
