"""Cross-check the generated verifier and prompt against all four pinned notebooks."""
import argparse
import importlib.util
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from human_behavior_bench.adapter import PACKAGE, VISIBLE, task_id
from notebooks import load_pinned


def run(notebooks, dataset):
    sys.dont_write_bytecode = True
    counts, labels = Counter(), []
    checks = 0
    for category, cells, cases, ns, _ in load_pinned(notebooks):
        assert cells[2] + "\n" == (PACKAGE / "protocol.py").read_text()
        labels.extend(cases)
        for case in cases:
            task = dataset / task_id(case)
            check = task / "tests" / "grade.py"
            spec = importlib.util.spec_from_file_location("generated_verifier", check)
            verifier = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(verifier)
            visible = json.loads((task / "environment/case.json").read_text())
            assert visible == {key: case[key] for key in VISIBLE}
            assert (task / "instruction.md").read_text().startswith(ns["build_prompt"](case))
            assert json.loads((task / "tests/reference.json").read_text()) == case
            assert (task / "tests/protocol.py").read_text() == cells[2] + "\n"
            n = len(case["options"])
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "prediction.json"
                for values in (case["ground_truth"], case["baseline"], [1]*n, [-1]+[2]*(n-1),
                               ["0.2"]*n, [], [0]*n, ["NaN"]*n, ["inf"]*n):
                    pred = ns["coerce_prediction"](values, case)
                    expected = ns["summarize_case"](case, [pred] if pred is not None else [],
                                                    int(pred is None))
                    path.write_text(json.dumps({"values": values}))
                    assert verifier.grade(case, path) == expected
                    checks += 1
                path.write_text("{")
                assert verifier.grade(case, path)["reward"] == 0
                path.unlink()
                assert verifier.grade(case, path)["reward"] == 0
                checks += 2
            oracle = verifier.grade(case, task / "solution/prediction.json")["reward"]
            counts[oracle] += 1
    assert labels == json.loads((PACKAGE / "cases.json").read_text())
    return dict(tasks=len(labels), verifier_checks=checks, oracle_rewards=dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("notebooks", type=Path)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.notebooks, args.dataset), indent=2))
