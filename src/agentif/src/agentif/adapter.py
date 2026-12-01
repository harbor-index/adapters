"""Generate Harbor tasks from AgentIF (THU-KEG/AgentIF, pinned commit).

One upstream instruction (one record of data/eval.json) becomes one Harbor task:

- instruction.md            the conversation rendered for CLI agents (unchanged message text)
- environment/messages.json the upstream `input` messages, unchanged (used by agentif-direct)
- tests/reference.json      the full upstream record (input + constraints), verifier-only
- tests/code4eval/          the unmodified upstream evaluator
- solution/solve.sh         writes the oracle reply when one exists (see oracle/README.md)
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import urllib.request
from pathlib import Path

UPSTREAM_REPO = "https://github.com/THU-KEG/AgentIF"
UPSTREAM_COMMIT = "1a117691c518b88376dddf80e227ea8a4b3ec0b3"
EVAL_JSON_URL = f"https://raw.githubusercontent.com/THU-KEG/AgentIF/{UPSTREAM_COMMIT}/data/eval.json"
EVAL_JSON_SHA256 = "bab4bb092a338bc27743075c4975c4d4114288319da993a6ba51bec690e47361"
EXPECTED_TASKS = 707

TASK_ORG = "thu-keg"
TASK_PREFIX = "agentif"

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
UPSTREAM_DIR = PACKAGE_DIR / "upstream"
ORACLE_FILE = PACKAGE_DIR / "oracle" / "responses.json"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-agentif" / UPSTREAM_COMMIT

# Files of the upstream evaluator copied into every task's tests/code4eval/.
EVALUATOR_FILES = ("1.evaluation_api.py", "model.py", "cache.py")

LLM_STEPS = ("llm", "llm_conditional_check")
CODE_STEPS = ("code", "code_conditional_check")


def task_id_for(index: int) -> str:
    """Stable id from the record's position in the pinned eval.json.

    Upstream has no unique id (`id` is missing on 178 records and repeats on others, and 15
    records are exact duplicates), so the pinned file order is the only stable key.
    """
    return f"{TASK_PREFIX}-{index:03d}"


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
            'in the adapter." >&2\nexit 1'
        )
    encoded = base64.b64encode(oracle["response"].encode("utf-8")).decode("ascii")
    lines = [encoded[i : i + 76] for i in range(0, len(encoded), 76)]
    return "base64 -d > /workspace/response.txt <<'AGENTIF_ORACLE'\n" + "\n".join(lines) + "\nAGENTIF_ORACLE"


def task_features(record: dict) -> dict:
    steps = [[s["type"] for s in c["evaluation"]] for c in record["constraints"]]
    return {
        "language": "zh"
        if any("一" <= ch <= "鿿" for m in record["input"] for ch in m["content"][:3000])
        else "en",
        "grading": "llm" if any(t.startswith("llm") for chain in steps for t in chain) else "code",
        "turns": "multi" if sum(m["role"] == "user" for m in record["input"]) > 1 else "single",
        "condition_only": ["llm_conditional_check"] in steps,
    }


# Parity / smoke subset: 20 tasks, fixed quotas per stratum. AgentIF has no English multi-turn
# and no Chinese or multi-turn code-only instructions, so those strata do not exist.
PARITY_QUOTAS = (
    # (description, predicate, count)
    ("condition-only constraint", lambda f: f["condition_only"], 1),
    (
        "en, LLM-judged, single-turn",
        lambda f: (f["language"], f["grading"], f["turns"]) == ("en", "llm", "single"),
        8,
    ),
    (
        "zh, LLM-judged, multi-turn",
        lambda f: (f["language"], f["grading"], f["turns"]) == ("zh", "llm", "multi"),
        5,
    ),
    (
        "zh, LLM-judged, single-turn",
        lambda f: (f["language"], f["grading"], f["turns"]) == ("zh", "llm", "single"),
        3,
    ),
    ("en, code-only, single-turn", lambda f: f["grading"] == "code", 3),
)


def parity_subset(records: list[dict]) -> list[int]:
    """Deterministic stratified 20-task subset.

    Within each stratum, tasks are ordered by sha256("agentif-parity:" + task id) and taken
    greedily, preferring agent applications not already picked so the subset spans different
    prompts. Selection depends only on the pinned data, never on model results.
    """
    chosen: list[int] = []
    agents: set[str] = set()
    feats = [task_features(r) for r in records]
    for _, predicate, count in PARITY_QUOTAS:
        pool = [i for i in range(len(records)) if predicate(feats[i]) and i not in chosen]
        pool.sort(key=lambda i: hashlib.sha256(f"agentif-parity:{task_id_for(i)}".encode()).hexdigest())
        fresh = [i for i in pool if records[i].get("agent_name") not in agents]
        picks = (fresh + [i for i in pool if i not in fresh])[:count]
        chosen.extend(picks)
        agents.update(records[i].get("agent_name") for i in picks)
    return sorted(chosen)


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
        **kwargs,
    ):
        if split not in ("full", "parity"):
            raise ValueError(f"unknown split {split!r} (full or parity)")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.source = source
        self.cache_dir = cache_dir
        self.split = split

    def load_records(self) -> list[dict]:
        records = json.loads(fetch_eval_json(self.source, self.cache_dir).read_text(encoding="utf-8"))
        if len(records) != EXPECTED_TASKS:
            raise ValueError(f"expected {EXPECTED_TASKS} records, found {len(records)}")
        return records

    def selected(self, records: list[dict]) -> list[tuple[int, dict]]:
        items = list(enumerate(records))
        if self.split == "parity":
            subset = set(parity_subset(records))
            items = [(i, r) for i, r in items if i in subset]
        if self.task_ids:
            wanted = set(self.task_ids)
            unknown = wanted - {task_id_for(i) for i, _ in items}
            if unknown:
                raise ValueError(f"unknown task ids: {sorted(unknown)}")
            items = [(i, r) for i, r in items if task_id_for(i) in wanted]
        if self.limit is not None:
            items = items[: self.limit]
        return items

    def export_upstream(self, path: Path) -> int:
        """Write the selected records as an upstream-format eval.json (same records, same order).

        Point upstream `run.sh --input-dir` at its folder to run the original side on exactly the
        tasks this adapter generates.
        """
        records = [r for _, r in self.selected(self.load_records())]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False, indent=4), encoding="utf-8")
        return len(records)

    def run(self) -> list[Path]:
        records = self.load_records()
        oracles = json.loads(ORACLE_FILE.read_text(encoding="utf-8")) if ORACLE_FILE.exists() else {}
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for index, record in self.selected(records):
            task_dir = self.output_dir / task_id_for(index)
            if task_dir.exists():
                if not self.overwrite:
                    continue
                shutil.rmtree(task_dir)
            self.write_task(task_dir, index, record, oracles.get(task_id_for(index)))
            written.append(task_dir)
        return written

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
            "{{VERIFIER_TIMEOUT}}": f"{max(300, 120 + 60 * n_llm)}.0",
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
