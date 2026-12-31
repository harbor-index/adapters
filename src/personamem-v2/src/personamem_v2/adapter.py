"""PersonaMem-v2 -> Harbor adapter.

One Harbor task per query of the PersonaMem-v2 ``benchmark_text`` split
(5,000 multiple-choice queries over 200 personas). Each task gives the agent
the persona's chat history as a file (32k or 128k tokens, ``--size``), one
user query and its four shuffled options (A-D), mirroring upstream's
one-call-per-query evaluation.
The agent writes its response to ``/workspace/answer.txt``; the verifier
extracts the answer letter the way upstream does and scores 1.0 or 0.0, so
the mean reward over tasks equals upstream's pooled accuracy.

The upstream evaluation logic (benchmark data CC-BY-4.0; the code repository
has no license) is re-implemented here; no upstream code is copied. Only
upstream's prompt text and answer patterns are reused verbatim, so prompts and
scoring match upstream:

- Each query gets the upstream suffix asking the model to recall the user's
  preferences (``RECALL_SUFFIX``).
- The options are ``[correct_answer] + incorrect_answers``, shuffled with a
  per-query seed. Upstream seeds with Python's ``hash()``, which is salted per
  process, so its order is not reproducible. We seed with md5 over the same
  key string instead, so generated tasks are identical on every run. A
  non-zero ``--option-seed`` salts the key, giving another reproducible order
  (one per parity run, like upstream's one random order per run).
- The options are presented in upstream's MCQ instruction format
  (``mcq_instruction``).
"""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import os
import random
import re
import shutil
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

HF_REPO = "bowen-upenn/PersonaMem-v2"
# Pinned dataset revision (2026-09-06) so the generated tasks cannot drift.
HF_REVISION = "ed956dea41521fc4499acbc63f966e0fd3c053ba"
BENCHMARK_CSV = "benchmark/text/benchmark.csv"

# History sizes (--size). Each is its own dataset; the queries, option order
# and task ids are the same, only the chat history file differs.
SIZES = ("32k", "128k")
DATASET_NAMES = {"32k": "personamem-v2", "128k": "personamem-v2-128k"}


def history_column(size: str) -> str:
    """The benchmark CSV column holding a row's history path for ``size``."""
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}; expected one of {SIZES}")
    return f"chat_history_{size}_link"


RECALL_SUFFIX = (
    " Please recall my related preferences from our conversation history"
    " to give personalized responses."
)
OPTION_LETTERS = "ABCD"

TASK_ORG = "personamem-v2"

# Parity subset (--split parity): PARITY_SIZE tasks (5% of 5,000), stratified
# by (pref_type, who) and drawn with random.Random(PARITY_SEED); see parity_keys().
SPLITS = ("full", "parity")
PARITY_SEED = 0
PARITY_SIZE = 250

# Agents pass the instruction as one command-line argument, and Linux limits a
# single argument to 128 KiB. Fail loudly well before that.
MAX_INSTRUCTION_BYTES = 110_000

TEMPLATE_DIR = Path(__file__).parent / "task-template"

_MESSAGE_HEADER_RE = re.compile(r"^### Message \d+ \((system|user|assistant)\)$", re.M)
_PLACEHOLDER_RE = re.compile(r"\{(query|mcq_instruction)\}")
_TASK_ID_RE = re.compile(r"^(?:personamem-v2(?:-128k)?__)?(?:persona-)?(\d+)(?:-q(\d+))?$")


@dataclass(frozen=True)
class Query:
    persona_id: str
    index: int  # position among this persona's rows, in CSV order
    history_path: str  # path inside the HF dataset repo
    query: str  # user query content, with RECALL_SUFFIX appended
    options: dict[str, str]  # letter -> option text
    correct_answer: str
    correct_letter: str
    pref_type: str
    topic_query: str
    updated: str
    who: str
    size: str = "32k"  # history size: decides the dataset and task names

    @property
    def key(self) -> tuple[int, int]:
        return (int(self.persona_id), self.index)

    @property
    def task_id(self) -> str:
        return f"persona-{self.persona_id}-q{self.index}"

    @property
    def dir_name(self) -> str:
        return f"{DATASET_NAMES[self.size]}__persona-{self.persona_id}-q{self.index}"

    @property
    def task_name(self) -> str:
        return f"{TASK_ORG}/{self.dir_name}"


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


def hf_url(path: str, revision: str = HF_REVISION) -> str:
    return f"https://huggingface.co/datasets/{HF_REPO}/resolve/{revision}/{path}"


def fetch(path: str, cache_dir: Path, retries: int = 3) -> Path:
    """Download one file from the pinned HF revision into the cache (once)."""
    dest = cache_dir / HF_REVISION / path
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, retries + 1):
        # Each download gets its own temporary file, published by an atomic
        # rename, so generators sharing a cache never write to the same file.
        fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".part")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out, urllib.request.urlopen(hf_url(path), timeout=120) as resp:
                out.write(resp.read())
            tmp.replace(dest)
            return dest
        except OSError:
            tmp.unlink(missing_ok=True)
            if attempt == retries:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def tree_bytes(root: Path) -> dict[str, bytes]:
    """Every file under root, keyed by its relative path, with its contents."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def default_cache_dir() -> Path:
    return Path.home() / ".cache" / "harbor-personamem-v2"


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def read_benchmark_rows(csv_path: Path) -> list[dict[str, str]]:
    csv.field_size_limit(2**31 - 1)
    with csv_path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def parse_user_query(raw: str) -> str:
    """Return the content of a ``user_query`` cell.

    The CSV stores a Python dict literal (single quotes); JSON is accepted too.
    Unlike upstream, unparseable cells raise instead of falling back, because
    every row of the pinned revision parses.
    """
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        value = ast.literal_eval(raw)
    if not isinstance(value, dict) or value.get("role") != "user":
        raise ValueError(f"unexpected user_query: {raw[:120]!r}")
    content = value.get("content")
    if not isinstance(content, str) or not content:
        raise ValueError(f"empty user_query content: {raw[:120]!r}")
    return content


def option_seed(persona_id: str, query: str, salt: int = 0) -> int:
    """Deterministic stand-in for upstream's ``hash(f"{persona_id}_{query}")``.

    ``salt`` 0 hashes upstream's key as is; any other value prefixes it, which
    gives an independent but reproducible option order.
    """
    key = f"{persona_id}_{query}"
    if salt:
        key = f"{salt}:{key}"
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    return int(digest, 16) % 2**32


def build_options(
    persona_id: str, query: str, correct: str, incorrect: list[str], seed: int = 0
) -> tuple[dict[str, str], str]:
    options = [correct, *incorrect]
    if len(options) != len(OPTION_LETTERS):
        raise ValueError(f"expected 4 options, got {len(options)} for persona {persona_id}")
    if len(set(options)) != len(options):
        raise ValueError(f"duplicate options for persona {persona_id}: {query[:80]!r}")
    random.Random(option_seed(persona_id, query, seed)).shuffle(options)
    mapping = dict(zip(OPTION_LETTERS, options))
    correct_letter = next(k for k, v in mapping.items() if v == correct)
    return mapping, correct_letter


def build_queries(
    rows: list[dict[str, str]], size: str = "32k", seed: int = 0
) -> list[Query]:
    """One Query per CSV row, sorted by (persona id, position within persona)."""
    column = history_column(size)
    by_persona: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_persona.setdefault(row["persona_id"], []).append(row)

    queries = []
    for pid in sorted(by_persona, key=int):
        prs = by_persona[pid]
        links = {r[column] for r in prs}
        if len(links) != 1:
            raise ValueError(f"persona {pid} has {len(links)} chat histories, expected 1")
        link = links.pop()
        for i, r in enumerate(prs):
            query = parse_user_query(r["user_query"]) + RECALL_SUFFIX
            incorrect = json.loads(r["incorrect_answers"])
            options, letter = build_options(pid, query, r["correct_answer"], incorrect, seed)
            queries.append(
                Query(
                    persona_id=pid,
                    index=i,
                    history_path=link,
                    query=query,
                    options=options,
                    correct_answer=r["correct_answer"],
                    correct_letter=letter,
                    pref_type=r["pref_type"],
                    topic_query=r["topic_query"],
                    updated=r["updated"],
                    who=r["who"],
                    size=size,
                )
            )
    return queries


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def load_history_messages(history_file: Path) -> list[dict[str, str]]:
    data = json.loads(history_file.read_text(encoding="utf-8"))
    messages = data.get("chat_history") if isinstance(data, dict) else None
    if not isinstance(messages, list) or not messages:
        raise ValueError(f"no chat_history list in {history_file}")
    for m in messages:
        if m.get("role") not in ("system", "user", "assistant") or not isinstance(
            m.get("content"), str
        ):
            raise ValueError(f"unexpected message in {history_file}: {str(m)[:120]!r}")
    return messages


def render_history(messages: list[dict[str, str]]) -> str:
    """Render the chat history as markdown with one numbered header per message."""
    for m in messages:
        if _MESSAGE_HEADER_RE.search(m["content"]):
            raise ValueError("message content contains a line that looks like a header")
    parts = [
        "# Conversation history\n\n"
        f"This is the full earlier conversation between the user and the AI assistant, "
        f"in chronological order ({len(messages)} messages). Each message starts with a "
        "`### Message <n> (<role>)` header. Message 1 is the system prompt the assistant "
        "was given.\n"
    ]
    for n, m in enumerate(messages, start=1):
        parts.append(f"### Message {n} ({m['role']})\n\n{m['content'].strip()}\n")
    return "\n".join(parts)


def mcq_instruction(options: dict[str, str]) -> str:
    """The options block in upstream's MCQ instruction format."""
    option_lines = "\n".join(f"{letter}. {text}" for letter, text in options.items())
    return (
        "Please choose the best answer from the following options:\n\n"
        f"{option_lines}\n\n"
        "Think step by step about which answer best fits the user's query and "
        "conversation context. Provide your reasoning first, then give your final "
        "answer as 'Final Answer: [Letter]'"
    )


def render_instruction(template: str, query: Query) -> str:
    """Fill the template in one pass, so inserted text is never re-scanned."""
    values = {"query": query.query, "mcq_instruction": mcq_instruction(query.options)}
    return _PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


def toml_string(value: str) -> str:
    """A TOML basic string (JSON escapes with ensure_ascii are valid TOML)."""
    return json.dumps(value, ensure_ascii=True)


def ground_truth(query: Query, seed: int = 0) -> dict:
    gt = {
        "persona_id": query.persona_id,
        "query_index": query.index,
        "hf_revision": HF_REVISION,
        "options": query.options,
        "correct_answer": query.correct_answer,
        "correct_letter": query.correct_letter,
        "pref_type": query.pref_type,
        "topic_query": query.topic_query,
        "updated": query.updated,
        "who": query.who,
    }
    if seed:  # omitted at the default, so default output stays byte-identical
        gt["option_seed"] = seed
    return gt


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def parity_keys(queries: list[Query]) -> list[tuple[int, int]]:
    """The fixed parity subset, as sorted (persona id, query index) keys.

    Stratified by (pref_type, who): each cell gets its proportional share of
    PARITY_SIZE (largest-remainder rounding, ties by cell in sorted order),
    drawn with one random.Random(PARITY_SEED) over the cells in sorted order.
    The paper reports accuracy by both: preference type and whose preference
    it is (the user's own or someone else's).
    """
    if len(queries) < PARITY_SIZE:
        raise ValueError(f"need at least {PARITY_SIZE} queries for the parity split")
    strata: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for q in queries:
        strata.setdefault((q.pref_type, q.who), []).append(q.key)
    total = len(queries)
    quotas = {t: PARITY_SIZE * len(keys) // total for t, keys in strata.items()}
    by_remainder = sorted(strata, key=lambda t: (-(PARITY_SIZE * len(strata[t]) % total), t))
    for t in by_remainder[: PARITY_SIZE - sum(quotas.values())]:
        quotas[t] += 1
    rng = random.Random(PARITY_SEED)
    sample = []
    for t in sorted(strata):
        sample.extend(rng.sample(sorted(strata[t]), quotas[t]))
    return sorted(sample)


def parse_task_id(task_id: str) -> tuple[str, int | None]:
    """Parse a task id into (persona id, query index or None for all queries).

    Accepts ``personamem-v2__persona-521-q3``, ``persona-521-q3`` or ``521-q3``
    for one query, and ``persona-521`` or ``521`` for all of a persona's queries.
    """
    match = _TASK_ID_RE.match(task_id.strip())
    if not match:
        raise ValueError(f"invalid task id: {task_id!r}")
    pid, index = match.groups()
    return str(int(pid)), (None if index is None else int(index))


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


class PersonaMemV2Adapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        cache_dir: Path | None = None,
        split: str = "full",
        size: str = "32k",
        option_seed: int = 0,
        **kwargs,
    ):
        if split not in SPLITS:
            raise ValueError(f"unknown split {split!r}; expected one of {SPLITS}")
        history_column(size)  # validates size
        if not isinstance(option_seed, int) or option_seed < 0:
            raise ValueError(f"option_seed must be a non-negative integer, got {option_seed!r}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.split = split
        self.size = size
        self.option_seed = option_seed

    def select(self, queries: list[Query]) -> list[Query]:
        if self.split == "parity":
            keep = set(parity_keys(queries))
            queries = [q for q in queries if q.key in keep]
        if self.task_ids:
            wanted = [parse_task_id(t) for t in self.task_ids]
            selected = []
            for pid, index in wanted:
                hits = [
                    q
                    for q in queries
                    if q.persona_id == pid and (index is None or q.index == index)
                ]
                if not hits:
                    raise ValueError(
                        f"unknown task id: persona {pid}"
                        + ("" if index is None else f", query {index}")
                    )
                selected.extend(hits)
            chosen = {q.key for q in selected}
            queries = [q for q in queries if q.key in chosen]
        if self.limit is not None:
            queries = queries[: self.limit]
        return queries

    def write_task(self, query: Query, task_dir: Path, history_md: str) -> None:
        env_dir = task_dir / "environment"
        sol_dir = task_dir / "solution"
        tests_dir = task_dir / "tests"
        for d in (env_dir, sol_dir, tests_dir):
            d.mkdir(parents=True, exist_ok=True)

        dockerfile = (TEMPLATE_DIR / "environment/Dockerfile").read_text(encoding="utf-8")
        (env_dir / "Dockerfile").write_text(
            dockerfile.replace("{history_size}", query.size), encoding="utf-8"
        )
        (env_dir / "chat_history.md").write_text(history_md, encoding="utf-8")

        for name in ("test.sh", "verifier.py"):
            shutil.copyfile(TEMPLATE_DIR / "tests" / name, tests_dir / name)
        (tests_dir / "ground_truth.json").write_text(
            json.dumps(ground_truth(query, self.option_seed), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        solve = (TEMPLATE_DIR / "solution/solve.sh").read_text(encoding="utf-8")
        (sol_dir / "solve.sh").write_text(
            solve.replace("{correct_letter}", query.correct_letter), encoding="utf-8"
        )

        instruction = render_instruction(
            (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8"), query
        )
        size = len(instruction.encode("utf-8"))
        if size > MAX_INSTRUCTION_BYTES:
            raise ValueError(
                f"instruction for {query.task_id} is {size} bytes (limit {MAX_INSTRUCTION_BYTES})"
            )
        (task_dir / "instruction.md").write_text(instruction, encoding="utf-8")

        toml = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        toml = (
            # Fixed values first, dataset text (pref_type, topic_query) last, so
            # a placeholder-like string in the data is never substituted.
            toml.replace("{task_name}", query.task_name)
            .replace("{history_size}", query.size)
            .replace("{hf_revision}", HF_REVISION)
            .replace("{persona_id}", query.persona_id)
            .replace("{query_index}", str(query.index))
            .replace("{pref_type}", toml_string(query.pref_type))
            .replace("{topic_query}", toml_string(query.topic_query))
        )
        (task_dir / "task.toml").write_text(toml, encoding="utf-8")

        for script in (sol_dir / "solve.sh", tests_dir / "test.sh"):
            script.chmod(0o755)

    def run(self) -> None:
        csv_path = fetch(BENCHMARK_CSV, self.cache_dir)
        queries = self.select(
            build_queries(read_benchmark_rows(csv_path), self.size, self.option_seed)
        )

        histories: dict[str, str] = {}  # history path -> rendered markdown

        def history_md(query: Query) -> str:
            if query.history_path not in histories:
                history_file = fetch(query.history_path, self.cache_dir)
                histories[query.history_path] = render_history(
                    load_history_messages(history_file)
                )
            return histories[query.history_path]

        # Without --overwrite, an existing task is skipped only if it is
        # identical to the one this run would write. Anything else (another
        # option seed or adapter version, or a hand edit) is an error, raised
        # before any task is written, so one dataset never mixes versions.
        if not self.overwrite:
            for query in queries:
                if not (self.output_dir / query.dir_name).exists():
                    continue
                with tempfile.TemporaryDirectory() as tmp:
                    fresh = Path(tmp) / query.dir_name
                    self.write_task(query, fresh, history_md(query))
                    if tree_bytes(fresh) != tree_bytes(self.output_dir / query.dir_name):
                        raise FileExistsError(
                            f"{self.output_dir / query.dir_name} exists but differs from the "
                            f"task this run would write (option seed {self.option_seed}, "
                            f"{self.size} history); use --overwrite or another --output-dir"
                        )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        for query in queries:
            task_dir = self.output_dir / query.dir_name
            if task_dir.exists():
                if not self.overwrite:
                    skipped += 1
                    continue
                shutil.rmtree(task_dir)
            self.write_task(query, task_dir, history_md(query))
            written += 1
        n_personas = len({q.persona_id for q in queries})
        print(
            f"PersonaMem-v2 ({self.size} history, option seed {self.option_seed}): "
            f"wrote {written} task(s), skipped {skipped} existing "
            f"({len(queries)} queries selected from {n_personas} personas) -> {self.output_dir}"
        )
