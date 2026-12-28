"""check-analysis: upstream's ``check_analysis`` tool as a shell command.

It reruns the saved analysis script twice in fresh sessions, as upstream's tool does
(``trialagentbench.tools.analysis.check_analysis_tool_v1``), prints that tool's JSON result and,
when the two runs agree, writes their result to ``scratch/estimates.csv``. It checks the output
contract only: the image holds no reference answer, truth or grading key.

The fresh sessions start from the task's supplied files as shipped in the image and the
``.py``/``.R`` files now in ``scratch/``. They run as an unprivileged user in directories of
their own, so files the script leaves elsewhere are not seen and do not persist.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

HOME = Path("/opt/trialagentbench")
sys.path.insert(0, str(HOME / "lib"))

WORKSPACE = Path("/workspace")
LOGS = Path("/logs")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="check-analysis", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument(
        "--language", choices=("python", "r"), help="Language of the saved script."
    )
    arguments = parser.parse_args()

    from trialagentbench.ports import ToolCall
    from trialagentbench.tools import analysis as analysis_tools
    from trialagentbench_verifier.evaluation.numerical import NumericalReportingContext
    from trialagentbench_verifier.runtime.execution_contracts import (
        RELEASE_EXECUTION_LIMITS_V1,
        ReplayInputArtifactV1,
    )
    from trialagentbench_verifier.runtime.executor import (
        _validate_scratch_tree,
        analysis_project_files,
    )

    task = json.loads((HOME / "check" / "task.json").read_text(encoding="utf-8"))
    context = NumericalReportingContext(
        checkpoint_id=task["task_id"],
        target_ids=tuple(task["target_ids"]),
        evidence_artifacts=tuple(
            ReplayInputArtifactV1.model_validate(row)
            for row in task["evidence_artifacts"]
        ),
    )
    scratch = WORKSPACE / "scratch"
    with tempfile.TemporaryDirectory(prefix="check-analysis-") as temporary:
        # The sandbox user must reach its session directories, which `docker` puts below here.
        os.chmod(temporary, 0o755)
        os.environ["DOCKER_HOST"] = temporary
        view = Path(temporary) / "item"
        shutil.copytree(HOME / "participant", view)
        (view / "scratch").mkdir()
        try:
            # The verifier refuses a hand-in that upstream's check of a scratch tree refuses.
            _validate_scratch_tree(scratch, RELEASE_EXECUTION_LIMITS_V1)
            for name in ("analysis.py", "analysis.R"):
                if (scratch / name).is_file() and not (scratch / name).is_symlink():
                    for source in analysis_project_files(scratch / name):
                        target = view / "scratch" / source.relative_to(scratch)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(source, target)
        except (OSError, ValueError, RecursionError) as error:
            reason = " ".join(str(error).split())[:500]
            print(
                json.dumps(
                    {
                        "status": "invalid_program",
                        "reproducible": False,
                        "error": reason,
                    }
                )
            )
            return 1
        call = ToolCall(
            id="check-analysis",
            name="check_analysis",
            arguments=json.dumps(
                {"language": arguments.language} if arguments.language else {}
            ),
        )
        # The tool closes the interactive session and opens a fresh one; this command has none.
        interactive = types.SimpleNamespace(
            snapshot_scratch=lambda: None, close=lambda: None
        )
        # /logs holds host mounts any user may write: closed to the script meanwhile.
        logs_mode = LOGS.stat().st_mode
        LOGS.chmod(0o700)
        try:
            execution, fresh = analysis_tools.check_analysis_tool_v1(
                call,
                session=interactive,  # type: ignore[arg-type]
                workspace=view,
                context=context,
                executor_limits=RELEASE_EXECUTION_LIMITS_V1,
                executor_image=None,
                analysis_language="python_r",
                reporting_interface="v1",
            )
            fresh.close()
        finally:
            LOGS.chmod(logs_mode)
        result = view / "scratch" / "estimates.csv"
        if json.loads(execution.output)["reproducible"] and result.is_file():
            scratch.mkdir(exist_ok=True)
            shutil.copyfile(result, scratch / "estimates.csv")
    print(execution.output)
    return 0 if execution.status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
