"""Generate Harbor tasks from AgentIF (THU-KEG/AgentIF, pinned commit).

One upstream instruction (one record of data/eval.json) becomes one Harbor task:

- instruction.md            the conversation rendered for CLI agents (unchanged message text)
- environment/messages.json the upstream `input` messages, unchanged (used by agentif-direct)
- tests/reference.json      the full upstream record (input + constraints), verifier-only
- tests/code4eval/          the unmodified upstream evaluator
- solution/solve.sh         writes the oracle reply when one exists (see oracle/README.md)

Task ids are zero-based positions in the pinned file (agentif-000 ... agentif-706). The splits
(`full`, `parity`, `sanity`) are defined here once and used by generation, the upstream export
and agentif-aggregate's completeness check.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

UPSTREAM_REPO = "https://github.com/THU-KEG/AgentIF"
UPSTREAM_COMMIT = "1a117691c518b88376dddf80e227ea8a4b3ec0b3"
EVAL_JSON_URL = f"https://raw.githubusercontent.com/THU-KEG/AgentIF/{UPSTREAM_COMMIT}/data/eval.json"
EVAL_JSON_SHA256 = "bab4bb092a338bc27743075c4975c4d4114288319da993a6ba51bec690e47361"
EXPECTED_TASKS = 707

TASK_ORG = "thu-keg"
TASK_PREFIX = "agentif"
TASK_ID_RE = re.compile(rf"^{TASK_PREFIX}-(\d{{3}})$")

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
UPSTREAM_DIR = PACKAGE_DIR / "upstream"
ORACLE_FILE = PACKAGE_DIR / "oracle" / "responses.json"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-agentif" / UPSTREAM_COMMIT

# Files of the upstream evaluator copied into every task's tests/code4eval/.
EVALUATOR_FILES = ("1.evaluation_api.py", "model.py", "cache.py")

LLM_STEPS = ("llm", "llm_conditional_check")
CODE_STEPS = ("code", "code_conditional_check")

# A solve.sh without an oracle reply creates this file (declared as an artifact in task.toml)
# and exits 1. The verifier refuses to score a trial that has it, so a missing oracle can never
# count as a pass, not even on the routing tasks where upstream accepts the empty reply.
ORACLE_MISSING_MARKER = "/workspace/agentif-oracle-missing"

# ----------------------------------------------------------------------------- splits
#
# parity: 50 of 707 tasks, fixed before any model or judge output existed. Rank every canonical
# task id by sha256("20261220:<task id>") (the seed is the date of the first parity review), take
# the first 50 and list them in source order. sanity: the first 10 of that ranking, a subset of
# parity, for the 5-10 task sanity stage both sides run before the parity runs.
PARITY_SEED = "20261220"
PARITY_SIZE = 50
SANITY_SIZE = 10
SPLITS = ("full", "parity", "sanity")


def task_id_for(index: int) -> str:
    """Stable id from the record's position in the pinned eval.json.

    Upstream has no unique id (`id` is missing on 178 records and repeats on others, and 15
    records are exact duplicates), so the pinned file order is the only stable key.
    """
    return f"{TASK_PREFIX}-{index:03d}"


def index_of(task_id: str) -> int:
    match = TASK_ID_RE.match(task_id)
    if not match or int(match.group(1)) >= EXPECTED_TASKS:
        raise ValueError(
            f"not an AgentIF task id: {task_id!r} (agentif-000 ... agentif-{EXPECTED_TASKS - 1})"
        )
    return int(match.group(1))


def _parity_ranking() -> list[str]:
    ids = [task_id_for(i) for i in range(EXPECTED_TASKS)]
    return sorted(ids, key=lambda t: hashlib.sha256(f"{PARITY_SEED}:{t}".encode()).digest())


def split_task_ids(split: str) -> list[str]:
    """The task ids of a split, in source order. The single definition of every split."""
    if split == "full":
        return [task_id_for(i) for i in range(EXPECTED_TASKS)]
    if split == "parity":
        return sorted(_parity_ranking()[:PARITY_SIZE], key=index_of)
    if split == "sanity":
        return sorted(_parity_ranking()[:SANITY_SIZE], key=index_of)
    raise ValueError(f"unknown split {split!r} (one of {', '.join(SPLITS)})")


# ----------------------------------------------------------------------------- data


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_eval_json(source: Path | None = None, cache_dir: Path = DEFAULT_CACHE_DIR) -> Path:
    """Return a local eval.json whose sha256 matches the pinned upstream file.

    `source` may be the eval.json itself or an AgentIF checkout. Without it the file is
    downloaded once from the pinned commit into `cache_dir`.
    """
    if source is not None:
        path = source / "data" / "eval.json" if source.is_dir() else source
    else:
        path = cache_dir / "eval.json"
        if not path.exists():
            cache_dir.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".json.partial")
            with urllib.request.urlopen(EVAL_JSON_URL, timeout=300) as response:
                partial.write_bytes(response.read())
            partial.replace(path)
    actual = sha256_file(path)
    if actual != EVAL_JSON_SHA256:
        raise ValueError(
            f"{path} has sha256 {actual}, expected {EVAL_JSON_SHA256} "
            f"(AgentIF data/eval.json at {UPSTREAM_COMMIT})"
        )
    return path


def count_steps(record: dict) -> tuple[int, int]:
    steps = [step["type"] for c in record["constraints"] for step in c["evaluation"]]
    return sum(t in LLM_STEPS for t in steps), sum(t in CODE_STEPS for t in steps)


# ----------------------------------------------------------------------------- verifier budget
#
# Upstream's judge client (model.py) makes up to 10 attempts per judge call, sleeping 3, 6, ...,
# 27 s between them (135 s in all), and each attempt is one OpenAI SDK call with the SDK's own
# default of 2 retries (3 HTTP requests), each with upstream's 600 s request timeout. A judge
# that hangs can therefore hold one call for 10 x 3 x 600 s, so no outer limit can cover a full
# outage. The budget below covers the normal case plus one fully stalled attempt anywhere in
# the task: a typical allowance per declared LLM step, one attempt whose three SDK requests all
# hit the 600 s timeout, and the whole back-off schedule. Past that the trial fails closed
# (VerifierTimeoutError: no reward, visible in the job's errors) instead of waiting for hours.
# Declared steps are an upper bound on calls: conditions can skip the steps after them.
JUDGE_REQUEST_TIMEOUT_SEC = 600  # upstream default (batch_eval passes no --judge_timeout)
SDK_REQUESTS_PER_ATTEMPT = 3  # openai DEFAULT_MAX_RETRIES = 2, plus the first request
UPSTREAM_BACKOFF_SEC = sum(3 * k for k in range(1, 10))  # 3 + 6 + ... + 27 = 135
VERIFIER_BASE_SEC = 120  # container start, imports, code checks
PER_LLM_STEP_SEC = 60  # unmeasured allowance per judge call; revisit after the judge smoke test
CODE_ONLY_TIMEOUT_SEC = 300


def verifier_timeout_sec(n_llm_steps: int) -> int:
    if n_llm_steps == 0:
        return CODE_ONLY_TIMEOUT_SEC
    stalled_attempt = SDK_REQUESTS_PER_ATTEMPT * JUDGE_REQUEST_TIMEOUT_SEC
    return VERIFIER_BASE_SEC + PER_LLM_STEP_SEC * n_llm_steps + stalled_attempt + UPSTREAM_BACKOFF_SEC


# ----------------------------------------------------------------------------- rendering


def render_conversation(messages: list[dict]) -> str:
    """Render upstream messages for CLI agents. Message text is reproduced verbatim."""
    blocks = []
    for message in messages:
        role = message["role"].upper()
        blocks.append(
            f"===== BEGIN {role} MESSAGE =====\n{message['content']}\n===== END {role} MESSAGE ====="
        )
    return "\n\n".join(blocks)


def solve_body(oracle: dict | None) -> str:
    if oracle is None:
        return (
            'echo "No oracle reply has been built for this task yet; see oracle/README.md '
            'in the adapter." >&2\n'
            f": > {ORACLE_MISSING_MARKER}\n"
            "exit 1"
        )
    encoded = base64.b64encode(oracle["response"].encode("utf-8")).decode("ascii")
    lines = [encoded[i : i + 76] for i in range(0, len(encoded), 76)]
    return "base64 -d > /workspace/response.txt <<'AGENTIF_ORACLE'\n" + "\n".join(lines) + "\nAGENTIF_ORACLE"


def tree_digest(root: Path) -> str:
    """Content digest of a task directory (paths, bytes and permission bits)."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
        digest.update(str(path.stat().st_mode & 0o777).encode())
    return digest.hexdigest()


def is_task_dir(path: Path) -> bool:
    return path.is_dir() and (path / "task.toml").is_file()


class SelectionError(ValueError):
    """Conflicting or invalid task-selection flags, or an output directory that does not fit."""


class AgentIFAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        source: Path | None = None,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        split: str = "full",
        oracle_file: Path = ORACLE_FILE,
        **kwargs,
    ):
        if split not in SPLITS:
            raise SelectionError(f"unknown split {split!r} (one of {', '.join(SPLITS)})")
        if split != "full" and (task_ids or limit is not None):
            raise SelectionError(
                f"--split {split} is a fixed sample; it cannot be combined with --task-ids or --limit"
            )
        if task_ids and limit is not None:
            raise SelectionError("use either --task-ids or --limit, not both")
        if limit is not None and limit < 1:
            raise SelectionError(f"--limit must be at least 1 (got {limit})")
        if task_ids is not None:
            if not task_ids:
                raise SelectionError("--task-ids needs at least one id")
            for task_id in task_ids:
                try:
                    index_of(task_id)
                except ValueError as exc:
                    raise SelectionError(str(exc)) from None
            duplicates = sorted({t for t in task_ids if task_ids.count(t) > 1})
            if duplicates:
                raise SelectionError(f"--task-ids repeats {duplicates}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.source = source
        self.cache_dir = cache_dir
        self.split = split
        self.oracle_file = oracle_file

    def load_records(self) -> list[dict]:
        records = json.loads(fetch_eval_json(self.source, self.cache_dir).read_text(encoding="utf-8"))
        if len(records) != EXPECTED_TASKS:
            raise ValueError(f"expected {EXPECTED_TASKS} records, found {len(records)}")
        return records

    def selected_ids(self) -> list[str]:
        ids = split_task_ids(self.split)
        if self.task_ids:
            wanted = set(self.task_ids)
            ids = [t for t in ids if t in wanted]
        if self.limit is not None:
            ids = ids[: self.limit]
        return ids

    def selected(self, records: list[dict]) -> list[tuple[int, dict]]:
        return [(index_of(t), records[index_of(t)]) for t in self.selected_ids()]

    def load_oracles(self) -> dict:
        if not self.oracle_file.exists():
            return {}
        return json.loads(self.oracle_file.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------------- generation

    def run(self) -> list[Path]:
        records = self.load_records()
        oracles = self.load_oracles()
        items = self.selected(records)
        wanted = {task_id_for(i) for i, _ in items}
        if self.split != "full" and self.output_dir.exists():
            # A split directory must hold exactly its sample. Refuse instead of deleting anything.
            foreign = sorted(
                p.name for p in self.output_dir.iterdir() if is_task_dir(p) and p.name not in wanted
            )
            if foreign:
                raise SelectionError(
                    f"{self.output_dir} already holds {len(foreign)} task(s) outside the {self.split} "
                    f"split (e.g. {foreign[:5]}); use an empty or dedicated directory"
                )
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written, stale = [], []
        for index, record in items:
            task_dir = self.output_dir / task_id_for(index)
            oracle = oracles.get(task_id_for(index))
            if task_dir.exists():
                if self.overwrite:
                    shutil.rmtree(task_dir)
                else:
                    if self.split != "full" and not self._matches(task_dir, index, record, oracle):
                        stale.append(task_dir.name)
                    continue
            self.write_task(task_dir, index, record, oracle)
            written.append(task_dir)
        if stale:
            raise SelectionError(
                f"{len(stale)} existing task(s) in {self.output_dir} differ from what this adapter "
                f"generates (e.g. {stale[:5]}); rerun with --overwrite"
            )
        return written

    def _matches(self, task_dir: Path, index: int, record: dict, oracle: dict | None) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / task_dir.name
            self.write_task(fresh, index, record, oracle)
            return tree_digest(fresh) == tree_digest(task_dir)

    def check_output_dir(self) -> list[str]:
        """Problems that keep `output_dir` from being exactly this selection (empty = exact)."""
        records = self.load_records()
        oracles = self.load_oracles()
        items = self.selected(records)
        wanted = {task_id_for(i) for i, _ in items}
        if not self.output_dir.is_dir():
            return [f"{self.output_dir} does not exist"]
        present = {p.name for p in self.output_dir.iterdir() if is_task_dir(p)}
        problems = [f"missing task {t}" for t in sorted(wanted - present)]
        problems += [f"unexpected task {t}" for t in sorted(present - wanted)]
        for index, record in items:
            task_dir = self.output_dir / task_id_for(index)
            if task_dir.name in present and not self._matches(
                task_dir, index, record, oracles.get(task_dir.name)
            ):
                problems.append(f"stale task {task_dir.name} (differs from a fresh generation)")
        return problems

    def write_task(self, task_dir: Path, index: int, record: dict, oracle: dict | None) -> None:
        task_id = task_id_for(index)
        task_name = f"{TASK_ORG}/{task_id}"
        n_llm, n_code = count_steps(record)
        agent_name = record.get("agent_name") or ""

        shutil.copytree(TEMPLATE_DIR, task_dir)
        replacements = {
            "{{TASK_NAME}}": task_name,
            "{{UPSTREAM_INDEX}}": str(index),
            "{{AGENT_NAME}}": json.dumps(agent_name, ensure_ascii=False),
            "{{AGENT_NAME_PLAIN}}": agent_name,
            "{{NUM_CONSTRAINTS}}": str(len(record["constraints"])),
            "{{NUM_LLM_STEPS}}": str(n_llm),
            "{{NUM_CODE_STEPS}}": str(n_code),
            "{{VERIFIER_TIMEOUT}}": f"{verifier_timeout_sec(n_llm)}.0",
            "{{ORACLE_MISSING_MARKER}}": ORACLE_MISSING_MARKER,
            "{{CONVERSATION}}": render_conversation(record["input"]),
            "{{SOLVE_BODY}}": solve_body(oracle),
        }
        for rel in ("task.toml", "instruction.md", "solution/solve.sh"):
            path = task_dir / rel
            text = path.read_text(encoding="utf-8")
            for key, value in replacements.items():
                text = text.replace(key, value)
            path.write_text(text, encoding="utf-8")

        (task_dir / "environment" / "messages.json").write_text(
            json.dumps(record["input"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        tests_dir = task_dir / "tests"
        reference = dict(record)
        reference["_harbor"] = {"task_name": task_name, "upstream_index": index}
        (tests_dir / "reference.json").write_text(
            json.dumps(reference, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (tests_dir / "judge.json").write_text(
            json.dumps(load_judge_config(), indent=2) + "\n", encoding="utf-8"
        )
        code_dir = tests_dir / "code4eval"
        code_dir.mkdir()
        for name in EVALUATOR_FILES:
            shutil.copy2(UPSTREAM_DIR / "code4eval" / name, code_dir / name)
        shutil.copy2(UPSTREAM_DIR / "LICENSE", code_dir / "LICENSE")
        shutil.copy2(UPSTREAM_DIR / "DATA_LICENSE", tests_dir / "DATA_LICENSE")
        for script in ("solution/solve.sh", "tests/test.sh"):
            (task_dir / script).chmod(0o755)

    # ------------------------------------------------------------------------- upstream export

    def export_upstream(self, input_dir: Path, id_map: Path | None = None) -> int:
        """Write the selected records as `<input_dir>/eval.json` for upstream `run.sh --input-dir`.

        The records are the pinned rows themselves, in source order, never renumbered. The
        directory holds nothing but eval.json (upstream's prediction script enumerates it), and
        the task-id mapping goes next to it, outside it. Refuses to touch a directory that holds
        anything else, so the pinned data/ directory can never be overwritten.
        """
        input_dir = Path(input_dir)
        id_map = Path(id_map) if id_map else input_dir.parent / f"{input_dir.name}.ids.json"
        if id_map.resolve().is_relative_to(input_dir.resolve()):
            raise SelectionError(f"the id map {id_map} must be outside the input directory {input_dir}")
        records = self.load_records()
        items = self.selected(records)
        payload = json.dumps([r for _, r in items], ensure_ascii=False, indent=4)
        target = input_dir / "eval.json"
        if input_dir.exists():
            others = sorted(p.name for p in input_dir.iterdir() if p.name != "eval.json")
            if others:
                raise SelectionError(f"{input_dir} must contain only eval.json, found {others}")
            if target.exists() and target.read_text(encoding="utf-8") != payload:
                raise SelectionError(f"{target} exists with different content; use a new directory")
        input_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding="utf-8")
        mapping = {
            "upstream_commit": UPSTREAM_COMMIT,
            "source_eval_json_sha256": EVAL_JSON_SHA256,
            "split": "custom" if (self.task_ids or self.limit is not None) else self.split,
            "parity_seed": PARITY_SEED if self.split != "full" else None,
            "exported_eval_json": str(target),
            "exported_eval_json_sha256": sha256_file(target),
            "tasks": [
                {"position": n, "task_id": task_id_for(i), "upstream_index": i, "upstream_id": r.get("id")}
                for n, (i, r) in enumerate(items)
            ],
        }
        id_map.parent.mkdir(parents=True, exist_ok=True)
        id_map.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return len(items)


def verify_export(input_dir: Path, id_map: Path, records: list[dict]) -> list[str]:
    """Problems with an upstream export (empty = every exported row is its pinned full-set row)."""
    input_dir, id_map = Path(input_dir), Path(id_map)
    problems = []
    names = sorted(p.name for p in input_dir.iterdir())
    if names != ["eval.json"]:
        problems.append(f"{input_dir} holds {names}, expected only eval.json")
    exported = json.loads((input_dir / "eval.json").read_text(encoding="utf-8"))
    mapping = json.loads(id_map.read_text(encoding="utf-8"))
    tasks = mapping["tasks"]
    if mapping.get("source_eval_json_sha256") != EVAL_JSON_SHA256:
        problems.append("id map names a different source eval.json")
    if sha256_file(input_dir / "eval.json") != mapping.get("exported_eval_json_sha256"):
        problems.append("eval.json changed after export")
    if len(exported) != len(tasks):
        problems.append(f"{len(exported)} exported records but {len(tasks)} ids in the map")
    for n, (row, task) in enumerate(zip(exported, tasks)):
        i = task["upstream_index"]
        if task["position"] != n or task["task_id"] != task_id_for(i):
            problems.append(f"map entry {n} is inconsistent: {task}")
        elif row != records[i]:
            problems.append(f"exported row {n} is not pinned row {i} ({task['task_id']})")
    if [t["upstream_index"] for t in tasks] != sorted(t["upstream_index"] for t in tasks):
        problems.append("exported rows are not in source order")
    split = mapping.get("split")
    if split in SPLITS and [t["task_id"] for t in tasks] != split_task_ids(split):
        problems.append(f"exported ids are not the {split} split")
    return problems


def load_judge_config() -> dict:
    """The judge parameters from upstream judge_configs/gpt-5.6-luna.yaml.

    Parsed by hand (flat `key: value` YAML) so generation needs no YAML dependency;
    tests/test_upstream_pins.py checks the result against a real YAML parser.
    """
    config = {}
    for line in (UPSTREAM_DIR / "judge_gpt-5.6-luna.yaml").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].rstrip()
        if not line or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        value = value.strip('"')
        config[key] = int(value) if value.isdigit() else _maybe_float(value)
    keep = ("name", "backbone", "base_url", "temperature", "max_tokens", "reasoning_effort")
    return {key: config[key] for key in keep}


def _maybe_float(value: str):
    try:
        return float(value)
    except ValueError:
        return value
