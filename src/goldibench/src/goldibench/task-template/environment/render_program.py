"""Render a program using the task's public operation policy and upstream renderer."""
import argparse
import json
from pathlib import Path

import ops


def load_program(path, allowed):
    def invalid_constant(value):
        raise ValueError(f"Non-finite JSON number: {value}")

    program = json.loads(Path(path).read_text(), parse_constant=invalid_constant)
    if not isinstance(program, dict) or any(not isinstance(v, dict) for v in program.values()):
        raise ValueError("Expected {module: {field: value}}")
    return ops.clean(program, allowed)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("program", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--task-dir", type=Path, default=Path.cwd())
    a = p.parse_args()
    task = json.loads((a.task_dir / "task.json").read_text())
    program, violations = load_program(a.program, task["allowed_modules"])
    a.output.parent.mkdir(parents=True, exist_ok=True)
    ops.render(a.task_dir / task["source_file"], program, a.output)
    print(json.dumps({"output": str(a.output), "violations": violations}))


if __name__ == "__main__":
    main()
