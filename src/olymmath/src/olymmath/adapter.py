"""Convert the pinned OlymMATH text-answer release to Harbor tasks."""
from __future__ import annotations

import ast
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from urllib.request import urlopen

UPSTREAM = "94e19ffb8b7b7abe0f10f0015620c2e1eb57bf67"
RAW = f"https://raw.githubusercontent.com/RUCAIBox/OlymMATH/{UPSTREAM}"
TEMPLATE_DIR = Path(__file__).parent / "task-template"
SPLITS = {
    "EN-EASY": "1d96903b3017abd80388005ca9ad68c8074540ad6f41ee7cd92ac79cbcf5bc0a",
    "EN-HARD": "f43b48f5569a5e6d3068e110f8ce6c5ec641ba4d6ba06d9a91a1c944526b7be4",
    "ZH-EASY": "133bf074b16702bfe938dfd1736373b0e093f460f232fb25f4c064ed948c52bc",
    "ZH-HARD": "f56746b739a20b3abf0c3daa3209cd2f48fc0663352bf7bdff34ae18b01fef58",
}
ASSETS = {
    "local_tester.py": "7072d308964cd11d471fb3a84f9c97ec43847314ce6453449c8c983a660cb634",
    "LICENSE": "ef797ff8176e6b1e3452388dbdddbaf505f26f0caaa43ade4018ce8401bf6deb",
    **{f"data/OlymMATH-{k}.jsonl": v for k, v in SPLITS.items()},
}
MARK = ".olymmath-generated"
# Exclude both translations of inherited issues without changing upstream assets.
RELEASE_EXCLUSIONS = {
    "olymmath-easy-29": "The published key omits the valid mirrored -sqrt(3) solution.",
    "olymmath-hard-96": "The strict first-index bound contradicts the published key.",
}


@dataclass(frozen=True)
class Record:
    task_id: str
    split: str
    problem: str
    answer: str
    subject: str


def load_assets(root: Path | None) -> dict[str, str]:
    """Use only files matching the precise upstream release."""
    files = {}
    for name, digest in ASSETS.items():
        if root is None:
            with urlopen(f"{RAW}/{name}", timeout=30) as response:
                data = response.read(256_001)
        else:
            data = (root / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {name}")
        files[name] = data.decode("utf-8")
    return files


def extract_grader(source: str) -> tuple[dict[str, str], str]:
    """Copy the exact pure upstream helpers; do not import vLLM or transformers."""
    tree = ast.parse(source)
    prompts = {}
    names = {"extract_boxed", "format_for_math_verify", "string_compare_answers"}
    pieces = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            pieces[node.name] = ast.get_source_segment(source, node)
        if isinstance(node, ast.Assign):
            for key in node.targets:
                if isinstance(key, ast.Name) and key.id in {"PROMPT_CN", "PROMPT_EN"}:
                    prompts[key.id] = ast.literal_eval(node.value)
    if prompts.keys() != {"PROMPT_CN", "PROMPT_EN"} or pieces.keys() != names:
        raise ValueError("Upstream scorer helpers or prompt constants not found")
    return prompts, f"# Extracted unmodified from OlymMATH local_tester.py at {UPSTREAM}\nimport re\n\n" + "\n\n".join(pieces[k] for k in sorted(names)) + "\n"


class OlymMathAdapter:
    def __init__(self, output_dir: Path, upstream_dir: Path | None = None):
        self.output_dir = output_dir
        self.files = load_assets(upstream_dir)
        self.prompts, self.helpers = extract_grader(self.files["local_tester.py"])
        self.rows = []
        known = set()
        for split in SPLITS:
            lang, level = split.split("-")
            rows = self.files[f"data/OlymMATH-{split}.jsonl"].splitlines()
            if len(rows) != 100:
                raise ValueError(f"Unexpected row count for {split}")
            for line in rows:
                row = json.loads(line)
                uid = row["unique_id"]
                if re.fullmatch(fr"OlymMATH-{level}-[0-9]+-{lang}", uid) is None or uid in known:
                    raise ValueError(f"Invalid or duplicate ID: {uid}")
                known.add(uid)
                self.rows.append(Record(uid.lower(), split, row["problem"], row["answer"], row["subject"]))

    def full_rows(self) -> list[Record]:
        return [row for row in self.rows
                if row.task_id.rsplit("-", 1)[0] not in RELEASE_EXCLUSIONS]

    def parity_rows(self) -> list[Record]:
        pairs: dict[str, dict[str, Record]] = {}
        for row in self.rows:
            key, language = row.task_id.rsplit("-", 1)
            pairs.setdefault(key, {})[language] = row
        for key, pair in pairs.items():
            if pair.keys() != {"en", "zh"} or pair["en"].answer != pair["zh"].answer:
                raise ValueError(f"Upstream bilingual pair mismatch: {key}")
        picked = []
        for level in ("easy", "hard"):
            eligible = (key for key in pairs if key.startswith(f"olymmath-{level}-")
                        and key not in RELEASE_EXCLUSIONS)
            keys = sorted(eligible, key=lambda k: hashlib.sha256(
                f"olymmath-parity-v2:{k}".encode()).digest())[:10]
            # Interleave strata so a small prefix includes both languages and levels.
            picked.append(keys)
        return [pairs[key][lang] for easy, hard in zip(*picked, strict=True)
                for key in (easy, hard) for lang in ("en", "zh")]

    def run(self, *, split: str = "full", task_ids: list[str] | None = None,
            limit: int | None = None, overwrite: bool = False) -> tuple[int, int]:
        if split not in ("full", "parity"):
            raise ValueError("Expected full or parity split")
        rows = self.parity_rows() if split == "parity" else self.full_rows()
        if task_ids:
            wanted = {uid.lower().rsplit("/", 1)[-1] for uid in task_ids}
            missing = wanted.difference(r.task_id for r in rows)
            if missing:
                raise ValueError(f"Task IDs not present in {split}: {', '.join(sorted(missing))}")
            rows = [r for r in rows if r.task_id in wanted]
        if limit is not None:
            if limit < 1:
                raise ValueError("Limit must be positive")
            rows = rows[:limit]
        for key in RELEASE_EXCLUSIONS:
            for lang in ("en", "zh"):
                stale = self.output_dir / f"{key}-{lang}"
                if stale.exists() or stale.is_symlink():
                    raise ValueError(
                        f"Excluded legacy task in output directory: {stale}; "
                        "choose a fresh --output-dir"
                    )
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
                    raise ValueError(f"Refusing to overwrite a directory not produced by this adapter: {target}")
            with tempfile.TemporaryDirectory(dir=self.output_dir, prefix=".generate-") as staging:
                work = Path(staging) / "task"
                shutil.copytree(TEMPLATE_DIR, work)
                self._populate(work, row)
                if target.exists():
                    shutil.rmtree(target)
                work.rename(target)
                generated += 1
        return generated, len(rows) - generated

    def _populate(self, work: Path, row: Record) -> None:
        english = row.split.startswith("EN")
        prefix = self.prompts["PROMPT_EN" if english else "PROMPT_CN"]
        output_message = (
            "Write your complete response to /logs/artifacts/answer.txt."
            if english else "请将完整回答写入 /logs/artifacts/answer.txt。"
        )
        def put(name: str, data: str) -> None:
            (work / name).write_text(data, encoding="utf-8", newline="\n")
        put("instruction.md", prefix + row.problem + "\n\n" + output_message + "\n")
        config = (work / "task.toml").read_text(encoding="utf-8")
        for k, v in {
            '"olymmath/template"': json.dumps("olymmath/" + row.task_id),
            '"template"': json.dumps(row.split),

            'difficulty = "hard"': "difficulty = " + json.dumps(row.split.split("-")[1].lower()),
            'subject = "mathematics"': "subject = " + json.dumps(row.subject, ensure_ascii=False),
        }.items():
            config = config.replace(k, v)
        put("task.toml", config)
        put("tests/upstream_helpers.py", self.helpers)
        put("tests/answer.json", json.dumps({"answer": row.answer}, ensure_ascii=False) + "\n")
        put("tests/LICENSE.olymmath", self.files["LICENSE"])
        put("solution/oracle.txt", "\\boxed{" + row.answer + "}\n")
        put(MARK, row.task_id + "\n")
