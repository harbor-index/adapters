"""Interpret runner output using the pinned TestPrism parser conventions.

The pytest and SWE family formats come from testprism/parsers at
7f1a5b6e5031a141e207e41da9484438ab4bda61.
"""

import json
import re
import sys
from pathlib import Path

_ANSI = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_PYTEST_STATUSES = "PASSED|FAILED|SKIPPED|XFAIL|XPASS|ERROR"
_PYTEST_PASSES = {"PASSED", "SKIPPED", "XFAIL"}
_PYTEST_SUMMARY = re.compile(r"=+\s*short test summary info\s*=+", re.IGNORECASE)
_PYTEST_VERBOSE = re.compile(
    r"^(\S+::\S+)\s+(" + _PYTEST_STATUSES + r")(?:\s+\(.+\))?(?:\s+\[[^\]]+\])?$"
)
_PYTEST_SHORT = re.compile(
    r"^(" + _PYTEST_STATUSES + r")\s+(\S+::\S+)(?:\s+-.*)?$"
)
_POLY_PASS = {"PAS", "PASS", "PASSED"}
_POLY_FAIL = {"FAI", "FAIL", "FAILED"}
_MARKERS = {"swebench": "SWEBench", "sweperf": "SWE-Perf", "swepolybench": "SWEPolyBench"}


def pytest_results(content):
    results = {}
    for raw in content.splitlines():
        match = _PYTEST_VERBOSE.fullmatch(raw.strip())
        if match:
            node, status = match.groups()
            results[node.split("::", 1)[1]] = status in _PYTEST_PASSES
    parts = _PYTEST_SUMMARY.split(content, maxsplit=1)
    if len(parts) == 2:
        for raw in parts[1].splitlines():
            line = raw.strip()
            if line.startswith("FAILED "):
                line = line.rsplit(" - ", 1)[0]
            match = _PYTEST_SHORT.fullmatch(line)
            if match:
                status, node = match.groups()
                results[node.split("::", 1)[1]] = status in _PYTEST_PASSES
    return results


def _poly_status(line):
    if " :: " in line:
        name, status = line.rsplit(" :: ", 1)
    elif ":" in line:
        name, status = line.rsplit(":", 1)
    else:
        name, status = "", line
    return name.strip(), status.strip().upper()


def poly_results(block):
    statuses = _POLY_PASS | _POLY_FAIL
    lines = []
    for raw in block:
        line = raw.rsplit(">", 1)[-1].strip()
        if not line:
            continue
        if " :: " not in line and not line.startswith(":") and not line.endswith((" :", "::")):
            if (line.startswith(("<", "[", "at ", "Caused by:", "Suppressed:"))
                    or "<" in line or re.search(r"(?:^|[A-Za-z0-9_$.])\.java:\d+\)", line)):
                continue
        lines.append(line)
    results = {}
    index = 0
    while index < len(lines):
        candidate = lines[index]
        index += 1
        while index < len(lines):
            _, status = _poly_status(candidate)
            _, following = _poly_status(lines[index])
            _, joined = _poly_status(candidate + lines[index])
            if status in statuses and (status in {"PASSED", "FAILED"}
                                       or following in statuses or joined not in statuses):
                break
            separator = " " if candidate.endswith(":") and following in statuses else ""
            candidate += separator + lines[index]
            index += 1
        name, status = _poly_status(candidate)
        if status not in statuses or (not name and (index != 1 or len(lines) != 1)):
            raise ValueError("Unrecognized SWEPolyBench result: {!r}".format(candidate))
        results[name or "tests"] = status in _POLY_PASS
    return results


def parse(parser, content):
    content = _ANSI.sub("", content)
    if parser == "pytest":
        return pytest_results(content)
    marker = _MARKERS[parser]
    lines = [line.strip() for line in content.splitlines()]
    start = "{} results starts here".format(marker)
    end = "{} results ends here".format(marker)
    if start not in lines or end not in lines:
        raise ValueError("Missing {} result markers".format(marker))
    first = lines.index(start)
    last = len(lines) - 1 - lines[::-1].index(end)
    if first >= last:
        raise ValueError("Misordered {} result markers".format(marker))
    block = [line for line in lines[first + 1:last] if not re.match(r"^\++ ", line)]
    if parser == "swepolybench":
        return poly_results(block)
    verdict = "\n".join(block).strip()
    if verdict not in {"PASSED", "FAILED"}:
        raise ValueError("Missing or invalid {} result".format(marker))
    return {"tests": verdict == "PASSED"}


def verdict(parser, expected, content, runner_code):
    # Original runners may report unrelated failing or skipped tests, and may
    # use their exit code for all of them together. Require each selected test
    # to have a positive observation. A crash or missing report cannot pass.
    if not expected:
        raise ValueError("Trusted test selection is empty")
    if runner_code >= 125:
        raise ValueError("Trusted runner failed to execute (exit {})".format(runner_code))
    results = parse(parser, content)
    missing = [name for name in expected if name not in results]
    if missing:
        raise ValueError("Missing trusted results: {}".format(", ".join(missing)))
    failed = [name for name in expected if not results[name]]
    if failed:
        print("Failed trusted tests: {}".format(", ".join(failed)), file=sys.stderr)
    return int(bool(failed))


def main():
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    content = Path(sys.argv[2]).read_text(encoding="utf-8", errors="replace")
    try:
        return verdict(spec["parser"], spec["tests"], content, int(sys.argv[3]))
    except ValueError as error:
        print("TestPrism Oracle: {}".format(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
