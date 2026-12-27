"""Oracle test suite: run TestSuiteBench's reference suite as one generated suite.

``solve.sh`` stages this file as ``/workspace/eval/oracle_run.py`` together with
the task's reference test branches (eth-sri/tsb-reference_tests) under
``/workspace/eval/reference/<branch>/``. ``eval/run.sh`` calls it from
``/workspace`` with the executable under test at ``/workspace/executable``.

For every non-ignored branch it mirrors upstream's reference evaluation
(``programbench.eval.eval.Evaluator._run_test_branch``): wipe ``/workspace``,
copy the branch in, restore ``./executable``, prepare ``.programbench-bin``
(upstream shell, verbatim), and run the branch's ``eval/run.sh`` with
pytest-rerunfailures (``--reruns=2 --reruns-delay=1``). Each branch's JUnit
testcases are renamed ``<branch>/<classname>.<name>``, matching upstream's
``branch/test`` naming, so the verifier's skipped/ignored test lists apply.
Branches that produce no results.xml contribute one failing testcase.

Upstream builds the benchmark so that this reference suite kills every
(non-skipped) mutant; the oracle therefore measures adapter wiring, not agent
capability. Standard library only; the task interpreter may be old.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

WORKSPACE = "/workspace"
BRANCH_TIMEOUT_SEC = 3600


def wipe(path):
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full, ignore_errors=True)
            if os.path.exists(full):
                subprocess.call(["rm", "-rf", full])
        else:
            try:
                os.unlink(full)
            except OSError:
                pass


def copy_tree_contents(src, dst):
    subprocess.check_call(["cp", "-a", src.rstrip("/") + "/.", dst])


def run_branch(branch_dir, stash, branch):
    wipe(WORKSPACE)
    copy_tree_contents(branch_dir, WORKSPACE)
    exe = os.path.join(WORKSPACE, "executable")
    if os.path.lexists(exe):
        os.unlink(exe)
    shutil.copy2(os.path.join(stash, "executable"), exe)
    os.chmod(exe, 0o755)
    subprocess.call(["sh", os.path.join(stash, "prepare_workspace_bin.sh")], cwd=WORKSPACE)
    for stale in ("eval/results.xml", "results.xml"):
        try:
            os.unlink(os.path.join(WORKSPACE, stale))
        except OSError:
            pass
    run_sh = os.path.join(WORKSPACE, "eval", "run.sh")
    if os.path.isfile(run_sh):
        with open(run_sh, errors="surrogateescape") as handle:
            text = handle.read()
        if "--timeout-method=thread" in text:
            with open(run_sh, "w", errors="surrogateescape") as handle:
                handle.write(text.replace("--timeout-method=thread", "--timeout-method=signal"))
    env = dict(os.environ)
    env["PYTEST_ADDOPTS"] = (env.get("PYTEST_ADDOPTS", "") + " --reruns=2 --reruns-delay=1").strip()
    env["PATH"] = os.path.join(WORKSPACE, ".programbench-bin") + ":" + env.get("PATH", "")
    proc = subprocess.Popen(
        ["bash", "-c", "chmod +x ./eval/run.sh && ./eval/run.sh"],
        cwd=WORKSPACE, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        proc.wait(timeout=BRANCH_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        pass
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait()
    results = os.path.join(WORKSPACE, "eval", "results.xml")
    if not os.path.isfile(results):
        return None
    try:
        return ET.parse(results).getroot()
    except ET.ParseError:
        return None


def iter_suites(root):
    tag = root.tag.rsplit("}", 1)[-1]
    if tag == "testsuite":
        return [root]
    return [child for child in root if child.tag.rsplit("}", 1)[-1] == "testsuite"]


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "oracle_branches.json")) as handle:
        branches = json.load(handle)

    stash = tempfile.mkdtemp(prefix="tsb-oracle-", dir="/var/tmp")
    stashed_eval = os.path.join(stash, "eval")
    shutil.move(here, stashed_eval)
    shutil.copy2(os.path.join(WORKSPACE, "executable"), os.path.join(stash, "executable"))
    shutil.copy2(os.path.join(stashed_eval, "prepare_workspace_bin.sh"), os.path.join(stash, "prepare_workspace_bin.sh"))
    saved_bin = os.path.join(stash, "programbench-bin")
    if os.path.isdir(os.path.join(WORKSPACE, ".programbench-bin")):
        shutil.copytree(os.path.join(WORKSPACE, ".programbench-bin"), saved_bin, symlinks=True)

    merged = ET.Element("testsuites")
    for branch in branches:
        root = run_branch(os.path.join(stashed_eval, "reference", branch), stash, branch)
        suite = ET.SubElement(merged, "testsuite", name=branch)
        if root is None:
            case = ET.SubElement(suite, "testcase", classname=branch + "/__oracle__", name="branch_results")
            ET.SubElement(case, "error", message="branch produced no results.xml")
            continue
        for src_suite in iter_suites(root):
            for case in src_suite.iter():
                if case.tag.rsplit("}", 1)[-1] != "testcase":
                    continue
                classname = case.get("classname") or ""
                if classname:
                    case.set("classname", branch + "/" + classname)
                else:
                    case.set("name", branch + "/" + (case.get("name") or ""))
                for child in list(case):
                    child_tag = child.tag.rsplit("}", 1)[-1]
                    if child_tag in ("system-out", "system-err", "properties"):
                        case.remove(child)
                    elif child.text and len(child.text) > 2000:
                        child.text = child.text[:2000] + "...[truncated]"
                suite.append(case)

    wipe(WORKSPACE)
    shutil.copy2(os.path.join(stash, "executable"), os.path.join(WORKSPACE, "executable"))
    if os.path.isdir(saved_bin):
        shutil.copytree(saved_bin, os.path.join(WORKSPACE, ".programbench-bin"), symlinks=True)
    os.makedirs(os.path.join(WORKSPACE, "eval"))
    ET.ElementTree(merged).write(os.path.join(WORKSPACE, "eval", "results.xml"), encoding="utf-8", xml_declaration=True)
    shutil.rmtree(stash, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
