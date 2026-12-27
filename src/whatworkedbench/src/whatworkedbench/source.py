"""Check paired inputs offline or run the pinned upstream Episode directly."""

import argparse
import asyncio
import hashlib
import io
import json
import runpy
import tarfile
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .adapter import REVISION, SHA256, SUBSETS, budget_for, slug
from .calculator import calculate
from .parity import ToolRejected, prompt_hash, run_episode


def prepare(archive, tasks, split, root):
    """Complete all checks before any inference. Only load code from the pinned tar."""
    raw = archive.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Expected the pinned WhatWorkedBench archive")
    names = SUBSETS[split]
    if {p.parent.name for p in tasks.glob("*/task.toml")} != {slug(n) for n in names}:
        raise ValueError(f"Expected exactly the {split} tasks")
    cases = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:

        def read(path):
            return tar.extractfile(f"WhatWorkedBench-{REVISION}/{path}").read()

        engine = read("whatworkedbench/episode.py")
        (root / "episode.py").write_bytes(engine)
        helpers = read("whatworkedbench/helpers.py")
        for task in json.loads(read("benchmark/manifest.json"))["instances"]:
            name = task["instance"]
            if name not in names:
                continue
            budget = budget_for(task)
            variant = "four" if task["dimensions"] == 4 else "six"
            public = read(f"benchmark/public/tasks/{name}.json")
            system = read(f"benchmark/prompts/{variant}_system.txt").decode().strip()
            prompt = (
                read(f"benchmark/prompts/{variant}_prompt.txt")
                .decode()
                .format(
                    budget=budget,
                    anchors=json.dumps(json.loads(public)["free_observations"]),
                    task=public.decode().strip(),
                )
            )
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ]
            env = tasks / slug(name) / "environment"
            if json.loads((env / "messages.json").read_bytes()) != messages:
                raise ValueError(f"Prompt mismatch for {name}")
            reference = read(f"benchmark/evaluator/references/{name}.json")
            for path, expected in {
                "wwb_helpers.py": helpers,
                "broker/wwb_helpers.py": helpers,
                "broker/episode.py": engine,
                "broker/budget": str(budget).encode(),
                "broker/reference.json": reference,
            }.items():
                if (env / path).read_bytes() != expected:
                    raise ValueError(f"{name}: mismatched {path}")
            (root / f"{name}.json").write_bytes(reference)
            cases[name] = (budget, messages)
    if cases.keys() != names:
        raise ValueError("Incomplete pinned manifest")
    return cases


class DirectSession:
    """Keep time and calculation limits around an independent upstream episode."""

    def __init__(self, episode, reference, budget):
        self.episode = episode
        episode.start(reference, budget)
        self.started = time.monotonic()
        self.calculations = 20

    async def dispatch(self, action, payload):
        if action == "calculate":
            if self.calculations <= 0:
                raise ToolRejected("Calculation unavailable")
            self.calculations -= 1
            action = "status"
        estimator = None
        if action == "submit":
            estimator = payload.get("estimator")
            if estimator is None:
                payload = payload["predictions_json"]
            else:
                observed = self.episode.action("status")["observations"]
                degree = 1 if estimator == "ridge_main" else 2
                result = await calculate(
                    "import json, wwb_helpers\n"
                    f"print(json.dumps(wwb_helpers.fit_surface(observations, degree={degree})['predictions']))",
                    observed,
                )
                if result["exit_code"]:
                    raise RuntimeError("Reference estimator failed")
                payload = json.loads(result["output"])
        elapsed = time.monotonic() - self.started
        if elapsed >= 1800:
            raise ToolRejected("Time budget exhausted")
        try:
            receipt = self.episode.action(action, payload)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ToolRejected(str(exc)) from exc
        if action == "submit":
            receipt["estimator"] = estimator
        return dict(
            receipt,
            elapsed=elapsed,
            remaining=1800 - elapsed,
            calculations_remaining=self.calculations,
        )


async def run_round(root, cases, split, model, output):
    episode = runpy.run_path(str(root / "episode.py"))["Episode"]
    with output.open("x", encoding="utf-8") as stream:
        for name, (budget, messages) in cases.items():
            session = DirectSession(episode(root / name), root / f"{name}.json", budget)
            report = await run_episode(model, messages, session.dispatch)
            if report["status"] == "submitted":
                metrics = session.episode.action("score")
                metrics.pop("prediction_table")
            else:
                metrics = {
                    "effect_recovery": 0,
                    "strict_effect_reconstruction": False,
                    "exact_optimal_choice": False,
                }
            print(
                json.dumps(dict(report, split=split, metrics=metrics)),
                file=stream,
                flush=True,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--split", choices=sorted(SUBSETS), required=True)
    parser.add_argument(
        "--model", help="Omit both --model and --output for offline checks only"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if bool(args.model) != bool(args.output):
        parser.error("Provide both --model and --output or neither")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = prepare(args.archive, args.tasks, args.split, root)
        print(
            json.dumps(
                {name: prompt_hash(messages) for name, (_, messages) in cases.items()}
            )
        )
        if args.model:
            asyncio.run(run_round(root, cases, args.split, args.model, args.output))


if __name__ == "__main__":
    main()
