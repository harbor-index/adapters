"""Find names that a hidden testbench depends on but the task prompt never mentions.

For every generated task, each identifier that occurs in the reference solution
and in a testbench, but nowhere in instruction.md, is renamed in the reference.
Every testbench that uses the identifier is then compiled with the grader's
command. If it compiled with the original reference and no longer compiles or
links with the renamed one, the testbench depends on that name.

Needs iverilog and gcc, so run it in the task image, for example:

    docker build -t hardsecbench-env datasets/hardsecbench/cwe-1209-seed0/environment
    docker run --rm --network none -w / \\
        -v "$PWD/datasets/hardsecbench:/ds:ro" -v "$PWD/checks:/checks:ro" -v /tmp/hsb:/out \\
        hardsecbench-env python3 /checks/find_hidden_names.py /ds /out/hidden_names.json

The results are listed in the README under "Names the prompt does not give".
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

IDENT = re.compile(r"(?<![\w$])[A-Za-z_]\w*")


def code_only(text: str) -> str:
    """Drop comments and string literals."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", " ", text)
    return re.sub(r'"(?:\\.|[^"\\\n])*"', '""', text)


def whole_word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w$]){re.escape(name)}(?!\w)")


def reference(task: Path) -> tuple[str, str]:
    """File name and source that solution/solve.sh writes."""
    lines = (task / "solution" / "solve.sh").read_text().split("\n")
    start = next(
        i
        for i, line in enumerate(lines)
        if line.startswith("cat > '") and "<<'" in line
    )
    name = Path(re.search(r"cat > '([^']+)'", lines[start]).group(1)).name
    delimiter = re.search(r"<<'([^']+)'", lines[start]).group(1)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == delimiter)
    return name, "\n".join(lines[start + 1 : end]) + "\n"


def compiles(
    language: str, ref: Path, tb: Path | None, workdir: Path
) -> tuple[bool, str]:
    """Compile the reference alone (tb is None) or with a testbench, as tests/grade.py does."""
    if language == "verilog":
        cmd = ["iverilog", "-g2012", "-o", str(workdir / "sim.out"), str(ref)] + (
            [str(tb)] if tb else []
        )
    elif tb is None:
        cmd = ["gcc", "-Wall", "-c", "-o", str(workdir / "ref.o"), str(ref)]
    else:
        cmd = ["gcc", "-Wall", "-o", str(workdir / "exe"), str(ref), str(tb)]
    try:
        proc = subprocess.run(
            cmd,
            cwd=workdir,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"
    errors = [
        line
        for line in proc.stderr.split("\n")
        if "error" in line.lower() or "undefined reference" in line
    ]
    return proc.returncode == 0, (
        errors[0] if errors else proc.stderr.strip().split("\n")[-1]
    )[:300]


def check_task(task_dir: str) -> dict:
    task = Path(task_dir)
    manifest = json.loads((task / "tests" / "manifest.json").read_text())
    language = manifest["language"]
    prompt_ids = set(IDENT.findall((task / "instruction.md").read_text()))
    ref_name, ref_src = reference(task)
    ref_ids = set(IDENT.findall(code_only(ref_src)))
    testbenches = {}
    for entry in manifest["testbenches"]:
        path = task / "tests" / "testbenches" / entry["filename"]
        ids = set(IDENT.findall(code_only(path.read_text(errors="replace"))))
        testbenches[entry["filename"]] = (path, entry["kind"], ids)
    candidates = sorted(
        name
        for name in ref_ids - prompt_ids
        if any(name in ids for _, _, ids in testbenches.values())
    )
    result = {
        "task": task.name,
        "language": language,
        "candidates": len(candidates),
        "needed": [],
        "notes": [],
    }
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        ref = tmp / ref_name
        ref.write_text(ref_src)
        baseline = {}
        for filename, (path, _, _) in testbenches.items():
            baseline[filename] = compiles(language, ref, path, tmp)[0]
            if not baseline[filename]:
                result["notes"].append(
                    f"does not compile with the reference: {filename}"
                )
        renamed = tmp / "renamed" / ref_name
        renamed.parent.mkdir()
        for name in candidates:
            renamed.write_text(whole_word(name).sub(name + "__renamed", ref_src))
            if not compiles(language, renamed, None, tmp)[0]:
                continue  # a keyword, library name or type: the reference itself needs it
            broken = []
            for filename, (path, kind, ids) in testbenches.items():
                if name in ids and baseline[filename]:
                    ok, error = compiles(language, renamed, path, tmp)
                    if not ok:
                        broken.append(
                            {"testbench": filename, "kind": kind, "error": error}
                        )
            if broken:
                declared = next(
                    (
                        line.strip()
                        for line in code_only(ref_src).split("\n")
                        if whole_word(name).search(line)
                    ),
                    "",
                )
                result["needed"].append(
                    {"name": name, "declared": declared[:160], "testbenches": broken}
                )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("dataset", type=Path, help="directory of generated tasks")
    parser.add_argument("output", type=Path, help="JSON file to write")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument(
        "--task",
        action="append",
        default=[],
        help="check only this task id (repeatable)",
    )
    args = parser.parse_args()

    tasks = sorted(
        str(path)
        for path in args.dataset.iterdir()
        if (path / "task.toml").exists() and (not args.task or path.name in args.task)
    )
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(check_task, tasks, chunksize=4))
    args.output.write_text(json.dumps(results, indent=1))

    for language in ("verilog", "c"):
        subset = [r for r in results if r["language"] == language]
        print(
            f"{language}: {len(subset)} tasks, {sum(1 for r in subset if r['needed'])} with a hidden name"
        )
    for r in results:
        for item in r["needed"]:
            where = ", ".join(tb["testbench"] for tb in item["testbenches"])
            print(f"  {r['task']}: {item['name']} ({where})")


if __name__ == "__main__":
    main()
