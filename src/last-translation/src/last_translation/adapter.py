"""Generate Harbor tasks for the Last Translation Benchmark (LTBv1-eval).

One task per LTBv1-eval item, except the four in EXCLUDED_IDS. The agent sees
upstream's own translation prompt for the item and writes its translation to /app/output/translation.txt. The
verifier (separate container) asks an LLM judge each of the item's
verification rules with upstream's verification prompt; the reward is 1 when
every rule passes, as in upstream's leaderboard scorer.

Data: data/v1.json from the Hugging Face dataset zouhar/last-translation-benchmark
at a pinned revision, checked against a pinned sha256.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .upstream import HF_DATASET, HF_REVISION, translation_prompt

DATA_SHA256 = "99fa3d547530b64b45fa3181811fba11281a013c53b9959091f770a5f6594b9f"
DATA_URL = f"https://huggingface.co/datasets/{HF_DATASET}/resolve/{HF_REVISION}/data/v1.json"
EVAL_TAG = "LTBv1-eval"
TASK_ORG = "last-translation-benchmark"
TASK_PREFIX = "ltbv1"
OUTPUT_PATH = "/app/output/translation.txt"
ANSWER_HEADING = "## Where to write the answer"
SPLITS = ("full", "parity", "sanity")
# The judge (gemini-3.1-pro-preview) fails the human reference of these items in most of five repeats
# (README, "Excluded items"), so their verdicts cannot be relied on. No split has them.
EXCLUDED_IDS = frozenset({378, 3999, 4220, 4465})
SAMPLE_SEED = 20261127
PARITY_SIZE = 70  # as drawn from all 911 items; the split is the draw without EXCLUDED_IDS (69)
SANITY_SIZE = 6
# Per-request timeout of a judge call (Harbor's verifier and the original-side runner).
# A judge call sends about 130 tokens and gets a short reply. A call that times out is an outage and is retried.
REQUEST_TIMEOUT_SEC = 120
JUDGE_ATTEMPTS = 6  # tests/judge.py MAX_ATTEMPTS (unit-tested)


def verifier_timeout_sec(n_rules: int) -> float:
    """Room for every rule's judge call to use all its attempts (backoff 1+2+...+32 s), plus a minute."""
    per_rule = JUDGE_ATTEMPTS * REQUEST_TIMEOUT_SEC + sum(min(60, 2**a) for a in range(JUDGE_ATTEMPTS))
    return float(n_rules * per_rule + 60)
TEMPLATE_DIR = Path(__file__).parent / "task-template"
# The parity and sanity splits, one item id per line (in the adapter folder's parity/).
ID_LISTS = {split: Path(__file__).resolve().parents[2] / "parity" / f"{split}_ids.txt" for split in ("parity", "sanity")}


@dataclass(frozen=True)
class Item:
    id: int
    source_text: str
    source_lang: str
    target_lang: str
    source_instructions: str | None
    rules: tuple[str, ...]
    reference: str

    @property
    def task_id(self) -> str:
        return f"{TASK_PREFIX}-{self.id}"

    @property
    def pair(self) -> str:
        return f"{self.source_lang} -> {self.target_lang}"


def load_data(data_path: Path | None = None, cache_dir: Path | None = None) -> list[dict]:
    """Read v1.json (download it at the pinned revision if no path is given)."""
    if data_path is None:
        cache_dir = cache_dir or Path.home() / ".cache" / "harbor-last-translation" / HF_REVISION
        cache_dir.mkdir(parents=True, exist_ok=True)
        data_path = cache_dir / "v1.json"
        if not data_path.exists():
            tmp = data_path.with_suffix(".part")
            urllib.request.urlretrieve(DATA_URL, tmp)
            tmp.rename(data_path)
    digest = hashlib.sha256(data_path.read_bytes()).hexdigest()
    if digest != DATA_SHA256:
        raise ValueError(
            f"{data_path} has sha256 {digest}, expected {DATA_SHA256} "
            f"(revision {HF_REVISION} of {HF_DATASET})"
        )
    return json.loads(data_path.read_text(encoding="utf-8"))


def eval_items(records: list[dict]) -> list[Item]:
    """The LTBv1-eval items, sorted by id. Every one is text only."""
    items = []
    for rec in records:
        if EVAL_TAG not in (rec.get("tags") or []):
            continue
        if rec.get("source_media"):
            raise ValueError(f"item {rec['id']} has source media; this adapter is text only")
        refs = [t["translation"] for t in rec.get("translations", []) if t.get("model") == "human"]
        if len(refs) != 1 or not refs[0]:
            raise ValueError(f"item {rec['id']} does not have exactly one human translation")
        rules = rec.get("verification_rules") or []
        if not rules:
            raise ValueError(f"item {rec['id']} has no verification rules")
        items.append(
            Item(
                id=int(rec["id"]),
                source_text=rec["source_text"],
                source_lang=rec["source_lang"],
                target_lang=rec["target_lang"],
                source_instructions=rec.get("source_instructions") or None,
                rules=tuple(rules),
                reference=refs[0],
            )
        )
    items.sort(key=lambda it: it.id)
    return items


def stratified_sample(items: list[Item], size: int, seed: int = SAMPLE_SEED) -> list[Item]:
    """Round-robin over language pairs in a seeded order, one random item per pair per round."""
    rng = random.Random(seed)
    by_pair: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        by_pair[it.pair].append(it)
    pairs = sorted(by_pair)
    rng.shuffle(pairs)
    for p in pairs:
        rng.shuffle(by_pair[p])
    picked: list[Item] = []
    while len(picked) < min(size, len(items)):
        for p in pairs:
            if by_pair[p] and len(picked) < size:
                picked.append(by_pair[p].pop())
    return sorted(picked, key=lambda it: it.id)


def select(items: list[Item], split: str) -> list[Item]:
    items = [it for it in items if it.id not in EXCLUDED_IDS]
    if split == "full":
        return items
    if split in ID_LISTS:
        # The id list file is the split: the original-side runner reads the same file.
        # (stratified_sample over all eval items is how the lists were drawn, EXCLUDED_IDS then left out; a unit test checks it.)
        by_id = {it.id: it for it in items}
        ids = read_id_list(ID_LISTS[split])
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise ValueError(f"{ID_LISTS[split]}: not items of the full split: {missing}")
        return [by_id[i] for i in ids]
    raise ValueError(f"unknown split {split!r}; choose from {SPLITS}")


def instruction_text(item: Item) -> str:
    """Upstream's prompt for the item, then where to put the answer (task-template/instruction.md)."""
    prompt = translation_prompt(
        item.source_text, item.source_lang, item.target_lang, item.source_instructions
    )
    template = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
    head, tail = template.split("{upstream_prompt}")
    return head + prompt + tail


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def write_task(item: Item, out_dir: Path, overwrite: bool = True) -> Path:
    task_dir = out_dir / item.task_id
    if task_dir.exists():
        if not overwrite:
            return task_dir
        shutil.rmtree(task_dir)
    # a test run leaves a compiled copy of judge.py in the template; it is no task file
    shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    toml_path = task_dir / "task.toml"
    toml_path.write_text(
        toml_path.read_text(encoding="utf-8")
        .replace("{task_name}", f"{TASK_ORG}/{TASK_PREFIX}__{item.id}")
        .replace("{description}", _toml_str(f"Last Translation Benchmark: translate a hard {item.pair} input; every hand-written verification rule must pass."))
        .replace("{source_lang}", _toml_str(item.source_lang))
        .replace("{target_lang}", _toml_str(item.target_lang))
        .replace("{verifier_timeout_sec}", str(verifier_timeout_sec(len(item.rules)))),
        encoding="utf-8",
    )
    (task_dir / "instruction.md").write_text(instruction_text(item), encoding="utf-8")
    (task_dir / "solution" / "reference.txt").write_text(item.reference, encoding="utf-8")
    (task_dir / "tests" / "item.json").write_text(
        json.dumps(
            {
                "id": item.id,
                "source_text": item.source_text,
                "source_lang": item.source_lang,
                "target_lang": item.target_lang,
                "verification_rules": list(item.rules),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    for p in (task_dir / "solution" / "solve.sh", task_dir / "tests" / "test.sh"):
        p.chmod(0o755)
    return task_dir


def generate(
    out_dir: Path,
    split: str = "full",
    data_path: Path | None = None,
    limit: int | None = None,
    task_ids: list[str] | None = None,
    overwrite: bool = False,
) -> list[Path]:
    """Write the split's tasks; task_ids ("ltbv1-337" or "337") narrows it; existing folders are kept unless
    overwrite, which also removes excluded tasks that an earlier version wrote."""
    items = select(eval_items(load_data(data_path)), split)
    if task_ids:
        wanted = {t if t.startswith(f"{TASK_PREFIX}-") else f"{TASK_PREFIX}-{t}" for t in task_ids}
        excluded = sorted(wanted & {f"{TASK_PREFIX}-{i}" for i in EXCLUDED_IDS})
        if excluded:
            raise ValueError(f"excluded from this adapter (README, Excluded items): {excluded}")
        unknown = wanted - {it.task_id for it in items}
        if unknown:
            raise ValueError(f"not in the {split} split: {sorted(unknown)}")
        items = [it for it in items if it.task_id in wanted]
    if limit is not None:
        items = items[:limit]
    out_dir.mkdir(parents=True, exist_ok=True)
    stale = [d for i in sorted(EXCLUDED_IDS) if (d := out_dir / f"{TASK_PREFIX}-{i}").exists()]
    if stale and not overwrite:
        raise ValueError(f"{out_dir} holds excluded tasks ({', '.join(d.name for d in stale)}); use overwrite or a new folder")
    for d in stale:
        shutil.rmtree(d)
    return [write_task(it, out_dir, overwrite=overwrite) for it in items]


class LastTranslationAdapter:
    """The adapter under the repository's naming: run() writes the tasks under self.output_dir."""

    def __init__(
        self,
        output_dir: Path,
        split: str = "full",
        data_path: Path | None = None,
        limit: int | None = None,
        task_ids: list[str] | None = None,
        overwrite: bool = False,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.split = split
        self.data_path = data_path
        self.limit = limit
        self.task_ids = task_ids
        self.overwrite = overwrite

    def run(self) -> list[Path]:
        return generate(self.output_dir, split=self.split, data_path=self.data_path, limit=self.limit,
                        task_ids=self.task_ids, overwrite=self.overwrite)


def read_id_list(path: Path) -> list[int]:
    """Item ids from a list file: one id per line; blank lines and # comments skipped."""
    if not path.is_file():
        raise FileNotFoundError(f"{path}: id list not found (the parity and sanity splits are the id lists in "
                                f"the adapter folder's parity/; run from a checkout of the adapter)")
    ids = [int(line.split("#", 1)[0]) for line in path.read_text(encoding="utf-8").splitlines()
           if line.split("#", 1)[0].strip()]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: an id appears more than once")
    if not ids:
        raise ValueError(f"{path}: no item ids")
    return ids


_TOKEN = re.compile(r"\b(?:sk|key|tok|Bearer)[-_ ][A-Za-z0-9_\-]{6,}|[A-Za-z0-9_\-]{32,}")


def scrub(text: str, limit: int = 300) -> str:
    """Error text safe to store: the API key and anything shaped like a token removed."""
    import os

    key = os.environ.get("OPENAI_API_KEY") or ""
    if len(key) >= 8:
        text = text.replace(key, "[redacted]")
    return _TOKEN.sub("[redacted]", text)[:limit]


def clean_base_url(base: str | None) -> str:
    """An API base URL as scheme://host[:port]/path, without credentials or query."""
    from urllib.parse import urlsplit

    parts = urlsplit(base or "https://api.openai.com/v1")
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}{parts.path.rstrip('/')}"


_SAFE = re.compile(r"^[a-z0-9-]+$")


def check_task_ids(paths: list[Path]) -> None:
    names = [p.name for p in paths]
    bad = [n for n in names if not _SAFE.match(n)]
    if bad or len(set(names)) != len(names):
        raise ValueError(f"task ids must be unique and match [a-z0-9-]+: {bad}")
