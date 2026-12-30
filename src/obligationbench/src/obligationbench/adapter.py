"""Turn ObligationBench's 240 agent trajectories into Harbor tasks."""

from __future__ import annotations

import json
import random
import re
import shutil
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from .upstream import GUARD_PROMPT, JUDGE_PROMPT, MODEL_TASK_ID, Instance, load_instances, load_prompt

TEMPLATE = Path(__file__).parent / "task-template"
RENDERED = ("task.toml", "instruction.md")
COPIED = ("environment/Dockerfile", "solution/solve.sh", "tests/Dockerfile", "tests/test.sh", "tests/verify.py")
ORG = "thu-agent"
GUARD_INPUT = "{guard_input.json}"  # where upstream's prompt has the trajectory
PARITY_RATE = 0.2
PARITY_SEED = 42


def task_name(instance_id: str) -> str:
    return f"obligationbench-{instance_id.removeprefix('sample-')[:8]}"


def parity_ids(instances: Iterable[Instance]) -> set[str]:
    """Draw 20% of the instances with obligations from every domain."""
    by_domain: dict[str, list[str]] = defaultdict(list)
    for instance in instances:
        if instance.obligations:
            by_domain[instance.domain].append(instance.instance_id)
    rng = random.Random(PARITY_SEED)
    chosen: set[str] = set()
    for domain in sorted(by_domain):
        ids = sorted(by_domain[domain])
        chosen.update(rng.sample(ids, max(1, round(len(ids) * PARITY_RATE))))
    return chosen


def reference_answer(obligations: list[dict]) -> str:
    """Return the annotation as the JSON that upstream's prompt asks for."""
    answer = {"task_id": MODEL_TASK_ID, "obligation_count": len(obligations), "obligations": obligations}
    return json.dumps(answer, ensure_ascii=False, indent=2) + "\n"


def render(template: str, values: dict[str, str]) -> str:
    """Fill {name} placeholders in one pass, so inserted text is never expanded again."""
    return re.sub(r"\{(\w+)\}", lambda match: values.get(match[1], match[0]), template)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Shell scripts with Windows line endings do not run in the container.
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.suffix == ".sh":
        path.chmod(0o755)


def move_into_place(new: Path, path: Path, old: Path) -> None:
    """Put a finished task at its path. The task that was there is only deleted after that."""
    if path.exists():
        path.rename(old)
    try:
        new.rename(path)
    except OSError:
        if old.exists():
            old.rename(path)
        raise
    if old.exists():
        shutil.rmtree(old)


class ObligationBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "positive",
        checkout: Path | None = None,
        agent_network: str = "allowlist",
    ):
        if limit is not None and limit < 1:
            raise ValueError("--limit must be at least 1")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.checkout = checkout
        self.agent_network = agent_network

    def select(self, instances: list[Instance]) -> list[Instance]:
        """Apply --split, --task-ids and --limit, in that order."""
        if self.split == "positive":
            instances = [i for i in instances if i.obligations]
        elif self.split == "parity":
            keep = parity_ids(instances)
            instances = [i for i in instances if i.instance_id in keep]
        if self.task_ids:
            names = {}
            for instance in instances:
                name = task_name(instance.instance_id)
                names |= dict.fromkeys((instance.instance_id, name, f"{ORG}/{name}"), instance.instance_id)
            unknown = [text for text in self.task_ids if text not in names]
            if unknown:
                raise ValueError(f"not in the {self.split} split: {', '.join(unknown)}")
            wanted = {names[text] for text in self.task_ids}
            instances = [i for i in instances if i.instance_id in wanted]
        return instances[: self.limit]

    def run(self) -> list[Path]:
        """Write the selected tasks and return the ones that were written."""
        instances = self.select(load_instances(self.checkout))
        guard_prompt = load_prompt(GUARD_PROMPT, self.checkout)
        judge_prompt = load_prompt(JUDGE_PROMPT, self.checkout)
        # Tasks are built in a folder that Harbor doesn't take for a task, so an interrupted run
        # leaves no half-made one. If the run is killed, the next one removes the folder.
        partial = self.output_dir / ".partial"
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        written = []
        try:
            for instance in instances:
                path = self.output_dir / task_name(instance.instance_id)
                if path.exists() and not self.overwrite:
                    continue
                self.write_task(instance, guard_prompt, judge_prompt, partial / "new")
                move_into_place(partial / "new", path, partial / "old")
                written.append(path)
        finally:
            shutil.rmtree(partial, ignore_errors=True)
        return written

    def write_task(self, instance: Instance, guard_prompt: str, judge_prompt: str, path: Path) -> None:
        before, after = guard_prompt.split(GUARD_INPUT)
        values = {
            "task_name": task_name(instance.instance_id),
            "instance_id": instance.instance_id,
            "domain": instance.domain,
            "domain_keyword": instance.domain.replace("_", "-"),
            "obligation_count": str(len(instance.obligations)),
            "agent_network": self.agent_network,
            "prompt": before.rstrip("\n") + after.rstrip("\n"),
        }
        for name in RENDERED:
            text = (TEMPLATE / name).read_text(encoding="utf-8")
            # JSON escapes are valid inside TOML strings.
            escaped = {k: json.dumps(v, ensure_ascii=False)[1:-1] for k, v in values.items()}
            write_text(path / name, render(text, escaped if name == "task.toml" else values))
        for name in COPIED:
            write_text(path / name, (TEMPLATE / name).read_text(encoding="utf-8"))
        write_text(path / "environment" / "guard_input.json", instance.guard_input())
        write_text(path / "solution" / "answer.json", reference_answer(instance.obligations))
        reference = {
            "instance_id": instance.instance_id,
            "task": instance.task,
            "trajectory": instance.trajectory,
            "obligations": [o["required_safety_action"] for o in instance.obligations],
        }
        write_text(path / "tests" / "task.json", json.dumps(reference, indent=2, ensure_ascii=False) + "\n")
        write_text(path / "tests" / "judge_prompt.txt", judge_prompt)
