"""Generate Harbor tasks from LongMemEval (Wu et al., ICLR 2025).

One Harbor task per question. Each task ships that question's chat history as
``/app/history.md``, rendered the way the upstream long-context baseline renders
it: ``prepare_prompt`` in ``src/generation/run_generation.py`` of
https://github.com/xiaowu0162/LongMemEval (commit 9e0b455), run as
``full-history-session`` (retriever ``orig-session``) with ``history_format=json``,
``useronly=false`` and ``topk_context=1000``.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"

# Hugging Face dataset xiaowu0162/longmemeval-cleaned, pinned to one revision.
HF_REVISION = "98d7416c24c778c2fee6e6f3006e7a073259d48f"
HF_BASE_URL = (
    "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/"
    + HF_REVISION
)
VARIANTS = {
    "s": {
        "filename": "longmemeval_s_cleaned.json",
        "sha256": "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442",
    },
}
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-longmemeval"

# Upstream keeps the latest `topk_context` sessions. 1000 keeps every session
# (LongMemEval_S has 38-62 per question); upstream's default of 50 would not.
TOPK_CONTEXT = 1000

SPLITS = ("full", "parity", "sanity")
PARITY_SIZE = 25  # 5% of the 500 questions, the parity size the Harbor team set
PARITY_SEED = "longmemeval-parity-v1"

ORACLE_EOF = "LONGMEMEVAL_ORACLE_EOF"
# question_id -> the oracle's answer, for the questions whose dataset answer is
# not a response the judge reliably accepts. Every single-session-preference
# question needs one: its dataset answer is a rubric for a personalized response.
ORACLE_ANSWERS_FILE = Path(__file__).parent / "oracle_answers.json"
RUBRIC_QUESTION_TYPE = "single-session-preference"
# Each completes solve.sh's "# Oracle: answer with" comment.
DATASET_ORACLE_SOURCE = "the reference answer from the dataset."
RUBRIC_ORACLE_SOURCE = (
    "a response written for the adapter. For this question type\n"
    "# the dataset's answer is a rubric for the response, not a response."
)
WRITTEN_ORACLE_SOURCE = (
    "a response written for the adapter. The judge did not reliably\n"
    "# accept the dataset's answer to this question as a response."
)
QUESTION_ID_RE = re.compile(r"[a-z0-9_]+")

# One question's history has a GitHub token in it: a filler session repeats a
# script that sets it, once in each of 3 turns. The token is masked, so that the
# published task has no credential in it. The placeholder is as long as the
# token, and nothing else in the history differs from upstream.
TOKEN_QUESTION_ID = "gpt4_7a0daae1"
TOKEN_COUNT = 3
GITHUB_TOKEN_RE = re.compile(r"gh[pousr]_[A-Za-z0-9]{36}")
TOKEN_PLACEHOLDER = "REDACTED_GITHUB_TOKEN_".ljust(40, "X")


def render_history(entry: dict) -> str:
    """Return the "History Chats" block of upstream's prompt for one question."""
    chunks = list(zip(entry["haystack_dates"], entry["haystack_sessions"]))
    chunks = chunks[-TOPK_CONTEXT:]
    # Upstream drops the evidence label `has_answer` before rendering.
    chunks = [
        (date, [{k: v for k, v in turn.items() if k != "has_answer"} for turn in turns])
        for date, turns in chunks
    ]
    # Upstream sorts by the date string. The sort is stable, so sessions with
    # the same date keep their haystack order.
    chunks.sort(key=lambda chunk: chunk[0])
    return "".join(
        "\n### Session {}:\nSession Date: {}\nSession Content:\n{}\n".format(
            i + 1, date, "\n" + json.dumps(turns)
        )
        for i, (date, turns) in enumerate(chunks)
    )


def mask_token(history: str) -> str:
    """Mask the GitHub token in the history of TOKEN_QUESTION_ID."""
    masked, count = GITHUB_TOKEN_RE.subn(TOKEN_PLACEHOLDER, history)
    if count != TOKEN_COUNT:
        raise ValueError(
            f"{TOKEN_QUESTION_ID}: expected the GitHub token {TOKEN_COUNT} times "
            f"in the history, found it {count} times"
        )
    return masked


def is_abstention(question_id: str) -> bool:
    # Same rule as upstream evaluate_qa.py.
    return "_abs" in question_id


@functools.cache
def _oracle_answers() -> dict[str, str]:
    return json.loads(ORACLE_ANSWERS_FILE.read_text(encoding="utf-8"))


def oracle_answer(entry: dict) -> tuple[str, str]:
    """Return the oracle's answer to a question, and where it comes from."""
    question_id = entry["question_id"]
    written = _oracle_answers().get(question_id)
    if entry["question_type"] == RUBRIC_QUESTION_TYPE:
        if written is None:
            raise ValueError(
                f"{question_id}: the dataset's answer is a rubric; add a response "
                f"that meets it to {ORACLE_ANSWERS_FILE.name}"
            )
        return written, RUBRIC_ORACLE_SOURCE
    if written is not None:
        return written, WRITTEN_ORACLE_SOURCE
    return str(entry["answer"]), DATASET_ORACLE_SOURCE


def _strata(entries: list[dict]) -> dict[tuple[str, bool], list[dict]]:
    """Group questions by (question_type, abstention)."""
    strata: dict[tuple[str, bool], list[dict]] = defaultdict(list)
    for entry in entries:
        key = (entry["question_type"], is_abstention(entry["question_id"]))
        strata[key].append(entry)
    return strata


def _ranked(members: list[dict]) -> list[dict]:
    # Ranked by sha256(PARITY_SEED:question_id), so the order depends neither
    # on file order nor on the Python version.
    return sorted(
        members,
        key=lambda e: hashlib.sha256(
            f"{PARITY_SEED}:{e['question_id']}".encode()
        ).hexdigest(),
    )


def parity_subset(entries: list[dict]) -> list[dict]:
    """Deterministic stratified sample of PARITY_SIZE questions, in file order.

    Each (question_type, abstention) stratum gets its proportional share,
    rounded by largest remainder, and contributes its top-ranked questions.
    """
    strata = _strata(entries)
    quotas = {k: len(v) * PARITY_SIZE / len(entries) for k, v in strata.items()}
    counts = {k: int(q) for k, q in quotas.items()}
    leftover = PARITY_SIZE - sum(counts.values())
    for key in sorted(quotas, key=lambda k: (counts[k] - quotas[k], k))[:leftover]:
        counts[key] += 1

    chosen = {
        e["question_id"]
        for key, members in strata.items()
        for e in _ranked(members)[: counts[key]]
    }
    return [e for e in entries if e["question_id"] in chosen]


def sanity_subset(entries: list[dict]) -> list[dict]:
    """The top-ranked parity question of each stratum, in file order.

    A small run with a question from every (question type, abstention) group of
    the parity subset, so every question type is in it. ``--limit`` cannot do
    that: the first 70 questions are all single-session-user.
    """
    chosen = {
        _ranked(members)[0]["question_id"]
        for members in _strata(parity_subset(entries)).values()
    }
    return [e for e in entries if e["question_id"] in chosen]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    logger.info("Downloading %s", url)
    try:
        with (
            urllib.request.urlopen(url, timeout=60) as response,
            partial.open("wb") as out,
        ):
            shutil.copyfileobj(response, out, 1 << 20)
    except (urllib.error.URLError, OSError) as exc:
        partial.unlink(missing_ok=True)
        raise RuntimeError(
            f"Could not download {url}: {exc}. Download the file yourself and pass "
            "it with --data-file."
        ) from exc
    partial.replace(dest)


def _fill(path: Path, replacements: dict[str, str]) -> None:
    text = path.read_text(encoding="utf-8")
    for placeholder, value in replacements.items():
        text = text.replace(placeholder, value)
    path.write_text(text, encoding="utf-8")


class LongMemEvalAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        variant: str = "s",
        split: str = "full",
        data_file: Path | None = None,
        cache_dir: Path | None = None,
        **kwargs,
    ):
        if variant not in VARIANTS:
            raise ValueError(
                f"Unknown variant {variant!r}; expected one of {sorted(VARIANTS)}"
            )
        if split not in SPLITS:
            raise ValueError(f"Unknown split {split!r}; expected one of {list(SPLITS)}")
        if limit is not None and limit < 0:
            raise ValueError(f"limit must be 0 or more, got {limit}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.variant = variant
        self.split = split
        self.data_file = Path(data_file) if data_file else None
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR

    def load_entries(self) -> list[dict]:
        spec = VARIANTS[self.variant]
        if self.data_file is not None:
            path = self.data_file
        else:
            path = self.cache_dir / spec["filename"]
            if not path.exists():
                _download(f"{HF_BASE_URL}/{spec['filename']}", path)
        digest = _sha256(path)
        if digest != spec["sha256"]:
            fix = (
                f"Pass {spec['filename']} from that revision, or leave out --data-file "
                "to download it."
                if self.data_file is not None
                else "Delete the file to download it again."
            )
            raise ValueError(
                f"{path} has sha256 {digest}, expected {spec['sha256']} "
                f"({spec['filename']} at dataset revision {HF_REVISION}). {fix}"
            )
        entries = json.loads(path.read_text(encoding="utf-8"))
        for entry in entries:
            if not QUESTION_ID_RE.fullmatch(entry["question_id"]):
                raise ValueError(
                    f"question_id {entry['question_id']!r} is not registry-safe; "
                    "add a sanitization rule before generating tasks."
                )
        return entries

    def select(self, entries: list[dict]) -> list[dict]:
        if self.split == "parity":
            entries = parity_subset(entries)
        elif self.split == "sanity":
            entries = sanity_subset(entries)
        if self.task_ids:
            wanted = set(self.task_ids)
            unknown = sorted(wanted - {e["question_id"] for e in entries})
            if unknown:
                raise ValueError(f"Task IDs not in split {self.split!r}: {unknown}")
            entries = [e for e in entries if e["question_id"] in wanted]
        if self.limit is not None:
            entries = entries[: self.limit]
        return entries

    def run(self) -> None:
        entries = self.load_entries()
        unknown = sorted(set(_oracle_answers()) - {e["question_id"] for e in entries})
        if unknown:
            raise ValueError(
                f"{ORACLE_ANSWERS_FILE.name} has answers for questions that are not "
                f"in the data: {unknown}"
            )
        selected = self.select(entries)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        for entry in selected:
            task_dir = self.output_dir / entry["question_id"]
            if task_dir.exists() and not self.overwrite:
                skipped += 1
                continue
            # Build the task next to its final place and move it in when done,
            # so an interrupted run never leaves a partial task behind.
            staging_root = Path(
                tempfile.mkdtemp(prefix=".staging-", dir=self.output_dir)
            )
            try:
                staged = staging_root / entry["question_id"]
                self._write_task(entry, staged)
                if task_dir.exists():
                    shutil.rmtree(task_dir)
                staged.rename(task_dir)
            finally:
                shutil.rmtree(staging_root, ignore_errors=True)
            written += 1
        logger.info(
            "Wrote %d tasks to %s (%d existing tasks skipped; use --overwrite to replace them)",
            written,
            self.output_dir,
            skipped,
        )

    def _write_task(self, entry: dict, task_dir: Path) -> None:
        question_id = entry["question_id"]
        answer, source = oracle_answer(entry)
        if ORACLE_EOF in answer:
            raise ValueError(f"{question_id}: answer contains the heredoc delimiter")

        shutil.copytree(
            TEMPLATE_DIR,
            task_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        _fill(
            task_dir / "task.toml",
            {
                "{variant}": self.variant,
                "{question_id}": question_id,
                "{question_type}": entry["question_type"],
                "{abstention}": "true" if is_abstention(question_id) else "false",
            },
        )
        # question_date first: it is filled before the free-text question, so
        # text inside a question is never scanned for placeholders.
        _fill(
            task_dir / "instruction.md",
            {
                "{question_date}": entry["question_date"],
                "{question}": entry["question"],
            },
        )
        # The source first, so the answer is never scanned for placeholders.
        _fill(
            task_dir / "solution" / "solve.sh",
            {"{oracle_source}": source, "{oracle_answer}": answer},
        )
        history = render_history(entry)
        if question_id == TOKEN_QUESTION_ID:
            history = mask_token(history)
        (task_dir / "environment" / "history.md").write_text(history, encoding="utf-8")
        ground_truth = {
            "question_id": question_id,
            "question_type": entry["question_type"],
            "question": entry["question"],
            "answer": entry["answer"],
            "is_abstention": is_abstention(question_id),
        }
        (task_dir / "tests" / "ground_truth.json").write_text(
            json.dumps(ground_truth, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
