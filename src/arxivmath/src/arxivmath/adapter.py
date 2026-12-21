"""Convert the pinned MathArena/arXivMath benchmark into Harbor tasks."""

from __future__ import annotations

from collections import UserDict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen

import pyarrow.parquet as pq
import yaml

UPSTREAM_CODE_REPO = "eth-sri/matharena"
UPSTREAM_CODE_REV = "d98156fa67822629b7554faabeeea5682f4ad0ca"
UPSTREAM_CODE_RAW = f"https://raw.githubusercontent.com/{UPSTREAM_CODE_REPO}/{UPSTREAM_CODE_REV}"

UPSTREAM_DATASET_REPO = "MathArena/arxivmath"
UPSTREAM_DATASET_REV = "f0a9cf83259855c31b37168eca646ec6f0e2598c"
UPSTREAM_DATASET_PATH = "data/train-00000-of-00001.parquet"
UPSTREAM_DATASET_URL = (
    f"https://huggingface.co/datasets/{UPSTREAM_DATASET_REPO}"
    f"/resolve/{UPSTREAM_DATASET_REV}/{UPSTREAM_DATASET_PATH}"
)

CODE_ASSETS: dict[str, str] = {
    "configs/competitions/arxiv/all.yaml": (
        "a057fdf7a8bcfdf915f31d72cd46a38efc18cd8f5f55cdd58a8b49a7f9fbb12c"
    ),
    "src/matharena/parser.py": (
        "0454fcd3a12b969a21cc31f0cc13af0f170a3941b1c3ecee89aef27b22d86b04"
    ),
    "src/matharena/parse_manual.py": (
        "8858daf09f0b8fda2326853874db13fe32d03b506464edcd8f96215db59a3936"
    ),
    "LICENSE": (
        "f7e6777b11f3e504790942ed94077fdba6f528db73978cd24123bf2191b08cc2"
    ),
}
DATASET_SHA256 = "cb16cc7ec456c953e7f122889fb87286df2390a875e32495c0a7649b1bbbf4b7"

MONTHS = ("december", "january", "february", "march")
EXPECTED_TOTAL_TASKS = 103
PARITY_PER_MONTH = 10
TEMPLATE_DIR = Path(__file__).parent / "task-template"
MARK = ".arxivmath-generated"

ARTIFACT_INSTRUCTION = (
    "Write your complete response, including your final answer inside "
    "\\boxed{}, to /logs/artifacts/answer.txt."
)


class _PromptFields(UserDict):
    """Match upstream MathArena _PromptFields formatting semantics."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


@dataclass(frozen=True)
class Record:
    task_id: str
    month: str
    problem_idx: int
    problem: str
    answer: str


def _fetch_verified_bytes(
    *,
    local_path: Path | None,
    url: str,
    expected_sha256: str,
    label: str,
    max_bytes: int = 10_000_000,
) -> bytes:
    if local_path is not None:
        data = local_path.read_bytes()
    else:
        with urlopen(url, timeout=30) as response:
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError(f"Asset {label} exceeded size limit ({max_bytes} bytes)")
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise ValueError(
            f"SHA-256 mismatch for {label}: expected {expected_sha256}, got {digest}"
        )
    return data


def load_upstream_code(upstream_dir: Path | None) -> dict[str, str]:
    """Load and SHA-256-verify pinned files from eth-sri/matharena."""
    files: dict[str, str] = {}
    for rel_path, digest in CODE_ASSETS.items():
        local_path = (upstream_dir / rel_path) if upstream_dir is not None else None
        raw = _fetch_verified_bytes(
            local_path=local_path,
            url=f"{UPSTREAM_CODE_RAW}/{rel_path}",
            expected_sha256=digest,
            label=rel_path,
        )
        files[rel_path] = raw.decode("utf-8")
    return files


def load_dataset_rows(dataset_file: Path | None) -> list[Record]:
    """Load and SHA-256-verify all 103 rows from MathArena/arxivmath."""
    raw = _fetch_verified_bytes(
        local_path=dataset_file,
        url=UPSTREAM_DATASET_URL,
        expected_sha256=DATASET_SHA256,
        label=UPSTREAM_DATASET_PATH,
    )
    table = pq.read_table(pq.BufferReader(raw)) if hasattr(pq, "BufferReader") else None
    if table is None:
        import pyarrow as pa

        table = pq.read_table(pa.BufferReader(raw))

    raw_rows = table.to_pylist()
    if len(raw_rows) != EXPECTED_TOTAL_TASKS:
        raise ValueError(
            f"Expected {EXPECTED_TOTAL_TASKS} upstream rows, found {len(raw_rows)}"
        )

    records: list[Record] = []
    seen_ids: set[str] = set()
    for row in raw_rows:
        competition = str(row.get("competition", "")).strip()
        if not competition.startswith("arxiv/"):
            raise ValueError(f"Unexpected competition value: {competition!r}")
        month = competition.split("/", 1)[1].lower()
        if month not in MONTHS:
            raise ValueError(f"Unexpected monthly cohort: {month!r}")

        problem_idx = int(row["problem_idx"])
        if problem_idx < 1:
            raise ValueError(f"Invalid problem_idx: {problem_idx}")

        problem = str(row.get("problem") or "")
        answer = str(row.get("answer") or "")
        if not problem.strip() or not answer.strip():
            raise ValueError(
                f"Empty problem or answer for {competition} #{problem_idx}"
            )

        task_id = f"arxivmath-{month}-{problem_idx:02d}"
        if task_id in seen_ids:
            raise ValueError(f"Duplicate task_id: {task_id}")
        seen_ids.add(task_id)

        records.append(
            Record(
                task_id=task_id,
                month=month,
                problem_idx=problem_idx,
                problem=problem,
                answer=answer,
            )
        )

    records.sort(key=lambda r: (MONTHS.index(r.month), r.problem_idx))
    return records


class ArxivMathAdapter:
    """Harbor adapter for the MathArena arXivMath (103-task) benchmark."""

    def __init__(
        self,
        output_dir: Path,
        *,
        upstream_dir: Path | None = None,
        dataset_file: Path | None = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.code_files = load_upstream_code(upstream_dir)
        self.comp_config = yaml.safe_load(
            self.code_files["configs/competitions/arxiv/all.yaml"]
        )
        if not isinstance(self.comp_config, dict):
            raise ValueError("Invalid configs/competitions/arxiv/all.yaml structure")
        if self.comp_config.get("n_problems") != EXPECTED_TOTAL_TASKS:
            raise ValueError(
                f"Expected n_problems={EXPECTED_TOTAL_TASKS} in all.yaml, "
                f"got {self.comp_config.get('n_problems')}"
            )
        if self.comp_config.get("strict_parsing", False) is not False:
            raise ValueError("Expected strict_parsing=false in arxiv/all.yaml")

        prompt_template = str(self.comp_config["instruction"])
        if "{problem}" not in prompt_template:
            prompt_template += "\n\n{problem}"
        self.prompt_template = prompt_template
        self.rows = load_dataset_rows(dataset_file)

    def full_rows(self) -> list[Record]:
        return list(self.rows)

    def parity_rows(self) -> list[Record]:
        """Deterministically sample 10 problems per monthly cohort (40 tasks), interleaved."""
        buckets: list[list[Record]] = []
        for month in MONTHS:
            cohort = [r for r in self.rows if r.month == month]
            ranked = sorted(
                cohort,
                key=lambda r: hashlib.sha256(
                    f"arxivmath-parity-v1:{r.task_id}".encode("utf-8")
                ).digest(),
            )
            if len(ranked) < PARITY_PER_MONTH:
                raise ValueError(
                    f"Month cohort {month} has only {len(ranked)} tasks (< {PARITY_PER_MONTH})"
                )
            buckets.append(ranked[:PARITY_PER_MONTH])
        # Interleave across the 4 monthly cohorts so any --limit prefix spans all cohorts.
        return [
            buckets[m][i]
            for i in range(PARITY_PER_MONTH)
            for m in range(len(MONTHS))
        ]

    def render_native_prompt(self, problem: str) -> str:
        """Render the exact byte-for-byte upstream MathArena prompt for a problem."""
        return self.prompt_template.format_map(_PromptFields({"problem": problem}))

    def run(
        self,
        *,
        split: str = "full",
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
    ) -> tuple[int, int]:
        if split not in ("full", "parity"):
            raise ValueError("Expected split to be 'full' or 'parity'")
        rows = self.parity_rows() if split == "parity" else self.full_rows()

        if task_ids:
            wanted = {uid.lower().rsplit("/", 1)[-1] for uid in task_ids}
            available = {r.task_id for r in rows}
            missing = wanted - available
            if missing:
                raise ValueError(
                    f"Task IDs not present in split '{split}': {', '.join(sorted(missing))}"
                )
            rows = [r for r in rows if r.task_id in wanted]

        if limit is not None:
            if limit < 1:
                raise ValueError("--limit must be a positive integer")
            rows = rows[:limit]

        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        for row in rows:
            target = self.output_dir / row.task_id
            if target.is_symlink():
                raise ValueError(f"Refusing symlink target: {target}")
            if target.exists():
                if not overwrite:
                    continue
                if not (target / MARK).is_file():
                    raise ValueError(
                        f"Refusing to overwrite directory not produced by this adapter: {target}"
                    )

            with tempfile.TemporaryDirectory(
                dir=self.output_dir, prefix=".generate-"
            ) as staging:
                work = Path(staging) / "task"
                shutil.copytree(TEMPLATE_DIR, work)
                self._populate(work, row)
                if target.exists():
                    shutil.rmtree(target)
                work.rename(target)
                generated += 1

        return generated, len(rows) - generated

    def _populate(self, work: Path, row: Record) -> None:
        def put(rel_path: str, text: str) -> None:
            dst = work / rel_path
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text, encoding="utf-8", newline="\n")

        native_prompt = self.render_native_prompt(row.problem).rstrip("\n")
        put("instruction.md", f"{native_prompt}\n\n{ARTIFACT_INSTRUCTION}\n")

        config = (work / "task.toml").read_text(encoding="utf-8")
        replacements = {
            '"matharena/arxivmath-template"': json.dumps(f"matharena/{row.task_id}"),
            'cohort = "template"': f"cohort = {json.dumps(row.month)}",
        }
        for old, new in replacements.items():
            if old not in config:
                raise ValueError(f"Placeholder {old!r} not found in task.toml template")
            config = config.replace(old, new, 1)
        put("task.toml", config)

        # Vendor unmodified pinned upstream parser modules into the separate verifier image.
        put(
            "tests/matharena/__init__.py",
            f'"""Pinned upstream parser modules from {UPSTREAM_CODE_REPO}@{UPSTREAM_CODE_REV}."""\n',
        )
        put("tests/matharena/parser.py", self.code_files["src/matharena/parser.py"])
        put(
            "tests/matharena/parse_manual.py",
            self.code_files["src/matharena/parse_manual.py"],
        )
        put("tests/LICENSE.matharena", self.code_files["LICENSE"])
        put(
            "tests/answer.json",
            json.dumps(
                {
                    "answer": row.answer,
                    "strict_parsing": False,
                    "typed_delimiters": True,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        )

        # Oracle solution writes the exact gold answer inside \boxed{...} without shell quoting.
        put("solution/oracle.txt", f"\\boxed{{{row.answer}}}\n")
        (work / "solution" / "solve.sh").chmod(0o755)
        (work / "tests" / "test.sh").chmod(0o755)
        put(MARK, f"{row.task_id}\n")
