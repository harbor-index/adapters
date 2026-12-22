"""Grade one TrialEval submission in the verifier container, with upstream's own code.

The analysis code runs through the ``docker`` stand-in of this image (docker.py). Four steps,
each one of upstream's functions: the submission check (``check_analysis_tool_v1``, what
``submit_response`` runs), the gate (``replay_numerical_program``: two more fresh runs must
reproduce the result of every target), the 30 replays (``replay_answer_v1``) and the score
(``reward.py``). Upstream's own loop has run the submission check already, so for a response it
handed in (``result_captured``) the gate compares with the result captured then.

The reward files are written once, at the end. A script that ends its own session raises
upstream's ``CodeExecutionSessionTerminated``, which upstream classes as the participant's
doing: that stage is lost and the answer is scored without it. Any other exception counts as a
fault of the grader: no reward file is left, ``grader_fault.txt`` says why, the exit is not 0.
What was handed in is hostile input and this program is root: it is moved with ``mv`` (follows
no link, opens no special file) and checked by upstream's validator before a session starts.
"""

from __future__ import annotations

import json
import math
import stat
import subprocess
import sys
import tempfile
import traceback
import types
from pathlib import Path
from typing import Any

TESTS = Path("/tests")
sys.path.insert(0, str(TESTS))
from reward import score_answer, trialeval_reward

sys.path.insert(0, "/opt/trialagentbench/lib")  # upstream's packages
from trialagentbench.ports import ToolCall
from trialagentbench.tools import analysis as analysis_tools
from trialagentbench.trialeval.outcome_submission import (
    bind_trialeval_numerical_input,
)
from trialagentbench.util.runtime_failures import (
    common_runtime_failure_type_v1,
)
from trialagentbench_verifier.evaluation import numerical, replay_scoring
from trialagentbench_verifier.evaluation.numerical import (
    NumericalReplay,
    NumericalReportingContext,
    replay_numerical_program,
)
from trialagentbench_verifier.evaluation.replay_bank import load_replay_bank
from trialagentbench_verifier.evaluation.replay_scoring import (
    replay_answer_v1,
    saved_source_sha256,
)
from trialagentbench_verifier.evaluation.trialeval import (
    TrialEvalGradingKeyRecordV1,
)
from trialagentbench_verifier.resources.truth_recovery import (
    SERIOUS_MISS_SE,
    TrialEvalCell,
    cell_error,
    no_effect_error,
    reference_cell,
)
from trialagentbench_verifier.runtime.execution_contracts import (
    RELEASE_EXECUTION_LIMITS_V1,
    ReplayInputArtifactV1,
)
from trialagentbench_verifier.runtime.executor import (
    _validate_scratch_tree,
    executor_session_capacity,
)

BANK_DIR = Path("/opt/trialagentbench/bank")
HANDOFF = Path("/workspace")  # where the two paths the agent handed in are put
LOGS = Path("/logs")
VERIFIER_LOGS = LOGS / "verifier"
ENTRYPOINTS = ("analysis.py", "analysis.R")
LIMITS = RELEASE_EXECUTION_LIMITS_V1
# The image id the docker command gives every image: upstream compares it with the replay's.
IMAGE = "sha256:" + "0" * 64
LOST = "participant_session_terminated"
# How upstream's errors about what a script left in scratch/ begin (runtime/executor.py).
SCRATCH_ERRORS = ("Scratch archive", "Agent scratch workspace")
# The most a report or a result table may hold. Upstream reads both into memory whole.
FILE_BYTES = 1 << 20
# The interactive session check_analysis_tool_v1 closes and replaces: this grader has none.
NO_SESSION = types.SimpleNamespace(snapshot_scratch=lambda: None, close=lambda: None)


def one_line(error: BaseException) -> str:
    return f"{type(error).__name__}: {' '.join(str(error).split())[:500]}"


def write_rewards(rewards: dict[str, float | int]) -> None:
    text = json.dumps(rewards, indent=1, sort_keys=True, allow_nan=False)
    (VERIFIER_LOGS / "reward.json").write_text(text + "\n")
    (VERIFIER_LOGS / "reward.txt").write_text(repr(float(rewards["reward"])))


def write_details(details: dict[str, Any]) -> None:
    # Plain JSON in ASCII: a number that is not finite is written as its name, and a file name
    # that is not valid UTF-8, which reaches a message as a lone surrogate, as its escape.
    plain = json.loads(json.dumps(details, default=str), parse_constant=str)
    (VERIFIER_LOGS / "details.json").write_text(
        json.dumps(plain, indent=1, sort_keys=True) + "\n"
    )


def bounded(read_table: Any) -> Any:
    """Return upstream's ``read_numerical_table`` refusing a file too large to be a result table."""

    def read(path: Path, *, target_ids: tuple[str, ...]) -> Any:
        if path.is_file() and path.stat().st_size > FILE_BYTES:
            raise ValueError(f"numerical export exceeds {FILE_BYTES} bytes")
        return read_table(path, target_ids=target_ids)

    return read


def memory_kills() -> int | None:
    """Return how many processes the kernel has killed at this container's memory limit, if known."""
    try:
        events = Path("/sys/fs/cgroup/memory.events").read_text().split()
        return int(events[events.index("oom_kill") + 1])
    except (OSError, ValueError, IndexError):
        return None


def lost(error: Exception) -> str:
    """Return upstream's failure type for a stage the script ended; raise a fault of the grader.

    Upstream's classifier calls two more things a plain runtime error that only the script can do:
    a tree nested deeper than upstream's recursive copy can follow (RecursionError), and links,
    special files or too much data in ``scratch/`` when a session is stopped (SCRATCH_ERRORS).
    """
    script = isinstance(error, RecursionError) or (
        isinstance(error, ValueError) and str(error).startswith(SCRATCH_ERRORS)
    )
    kind = LOST if script else common_runtime_failure_type_v1(error)
    if kind != LOST:
        raise error
    return kind


def take_scratch(workspace: Path) -> str | None:
    """Move the handed-in ``scratch/`` into the graded workspace; return why it cannot be graded."""
    source, target = HANDOFF / "scratch", workspace / "scratch"
    if not source.exists(follow_symlinks=False):
        target.mkdir()
        return None
    if not stat.S_ISDIR(source.lstat().st_mode):
        return "scratch is not a regular directory"
    subprocess.run(["mv", source, target], check=True)
    try:
        _validate_scratch_tree(target, LIMITS)
    except (OSError, ValueError, RecursionError) as error:
        return one_line(error)
    if (target / "estimates.csv").is_dir():  # upstream saves the script's result there
        return "scratch/estimates.csv is a directory"
    return None


def read_response() -> tuple[bool, bool]:
    """Return ``accept_incomplete`` and ``result_captured`` of a valid ``response.json``.

    Raise an error saying why it is not valid. ``result_captured`` is the parity runner's: upstream's
    ``submit_response`` has accepted the report and saved the script's result. Set by anyone else it
    earns nothing: the gate still has to reproduce the result that was handed in.
    """
    path = HANDOFF / "response.json"
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("not a regular file")
        if path.lstat().st_size > FILE_BYTES:
            raise ValueError(f"more than {FILE_BYTES} bytes")
        payload = json.loads(path.read_text(encoding="utf-8"))
    # Bad encoding and bad JSON are ValueErrors; nesting past the recursion limit is not.
    except (OSError, ValueError, RecursionError, MemoryError) as error:
        raise ValueError(f"response.json cannot be read: {error}") from error
    keys = set(payload) if isinstance(payload, dict) else {None}
    if not keys <= {"content", "accept_incomplete", "result_captured"}:
        raise ValueError(
            "response.json: an object with content, optionally accept_incomplete"
        )
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("response.json: content must be a non-empty Markdown report")
    flags = [payload.get(k, False) for k in ("accept_incomplete", "result_captured")]
    if not all(isinstance(flag, bool) for flag in flags):
        raise TypeError(
            "response.json: accept_incomplete and result_captured must be booleans"
        )
    return flags[0], flags[1]


def grade() -> None:
    """Score what was handed in and write the result files."""
    for module in (numerical, replay_scoring):
        module.read_numerical_table = bounded(module.read_numerical_table)
    config = json.loads((TESTS / "task_config.json").read_text(encoding="utf-8"))
    task_id = config["task_id"]
    record = TrialEvalGradingKeyRecordV1.model_validate_json(
        (TESTS / "grading_key_record.json").read_bytes()
    )
    if record.task_id != task_id:
        raise ValueError("grading key record belongs to another task")
    evidence = tuple(
        ReplayInputArtifactV1.model_validate(row)
        for row in config["evidence_artifacts"]
    )
    bank = load_replay_bank(
        BANK_DIR, expected_manifest_sha256=config["replay_bank_manifest_sha256"]
    )
    records = bank.records[task_id]
    reference = reference_cell(record, records)
    if reference.own_error is None:
        raise ValueError("the bank reference answered no replay of this task")
    no_effect = no_effect_error(record)
    imputed = max(no_effect, float(config["worst_fixed_analysis_error"]))
    reference_nae = cell_error(reference, imputed)

    def rewards_of(
        score: Any,
        scored_share: float,
        *,
        answered: bool,
        submitted: bool,
        reproduced: bool,
    ):
        answered_share = min(score.answered_share, scored_share)
        cell = TrialEvalCell(
            answerer="submission",
            task_id=task_id,
            status="answered" if answered else "missing",
            answered_share=answered_share,
            interval_coverage=score.interval_coverage,
            own_error=score.normalised_absolute_error,
        )
        nae = cell_error(cell, imputed)
        rewards: dict[str, float | int] = {
            "reward": trialeval_reward(
                submitted=submitted,
                reproduced=reproduced,
                answered_share=answered_share,
                error=score.normalised_absolute_error,
                reference_error=reference.own_error,
            ),
            "nae": nae,
            "e_ref": reference.own_error,
            "no_effect_error": no_effect,
            "serious_miss": int(nae - reference_nae >= SERIOUS_MISS_SE),
            "answered_share": answered_share,
            "reproduced": int(reproduced),
            "submitted": int(submitted),
            "regret_musd": score.replay_regret_musd,
        }
        unusable = sorted(
            name for name, value in rewards.items() if not math.isfinite(value)
        )
        if unusable:
            raise ValueError(f"not a finite number: {', '.join(unusable)}")
        return rewards

    def missing_answer(*, submitted: bool, reproduced: bool):
        score, scored_share, _ = score_answer(record.target, records, None)
        return rewards_of(
            score,
            scored_share,
            answered=False,
            submitted=submitted,
            reproduced=reproduced,
        )

    # /logs/verifier is a host mount whose own mode may not be enforced. Without search
    # permission on its parent, which is a directory of this container, analysis code cannot reach it.
    LOGS.chmod(0o700)
    primary_target_id = record.target.binding.estimand_id

    # The graded workspace is the task's participant files with the handed-in scratch/ in it.
    # It is not cleaned up: removing a tree thousands of levels deep takes more than Python's
    # recursion, and the container is discarded after this run.
    workspace = Path(tempfile.mkdtemp(prefix="trialeval-verify-")) / "item"
    subprocess.run(["cp", "-R", TESTS / "participant", workspace], check=True)
    handoff_error = take_scratch(workspace)
    accept_incomplete: bool | None = None
    result_captured = False
    response_error = None
    try:
        if handoff_error is None:
            accept_incomplete, result_captured = read_response()
    except (TypeError, ValueError) as error:
        response_error = str(error)

    # A report counts as upstream's submit_response counts it: the rerun of the saved script
    # succeeds, or the report sets accept_incomplete. The rerun saves its result over
    # scratch/estimates.csv, so it is not repeated for a result captured at submission: the gate
    # has to compare with that one, as upstream's grader does.
    submitted = result_captured
    submission_check = None
    session_loss: dict[str, str] = {}
    if accept_incomplete is not None and not result_captured:
        try:
            execution, replacement = analysis_tools.check_analysis_tool_v1(
                ToolCall(id="submit_response", name="check_analysis", arguments="{}"),
                session=NO_SESSION,  # type: ignore[arg-type]
                workspace=workspace,
                context=NumericalReportingContext(
                    checkpoint_id=task_id,
                    target_ids=tuple(config["target_ids"]),
                    evidence_artifacts=evidence,
                ),
                executor_limits=LIMITS,
                executor_image=None,
                analysis_language="python_r",
                reporting_cutoff=True,
                reporting_interface="v1",
            )
        except Exception as error:  # noqa: BLE001
            # Upstream's run fails here and its report is not accepted; no result is captured.
            session_loss["submission_check"] = str(error)
            submission_check = {
                "status": lost(error),
                "reproducible": False,
                "error": str(error),
                "accepted": False,
            }
        else:
            replacement.close()  # upstream reopens an interactive session; none is needed
            submitted = execution.status == "success" or accept_incomplete
            submission_check = {
                **json.loads(execution.output, parse_constant=str),
                "accepted": submitted,
            }

    with executor_session_capacity(1, queue=True):
        # Which scripts are there is decided as upstream's grader decides it: a path that
        # exists counts, whatever it is, so a folder named analysis.R beside analysis.py is
        # two entry scripts. (``check-analysis`` and the submission check ask for a file.)
        present = tuple(
            name for name in ENTRYPOINTS if (workspace / "scratch" / name).exists()
        )
        invalid = handoff_error is not None or len(present) == 2
        if invalid:
            gate = NumericalReplay(
                status="invalid_program",
                entrypoint="",
                target_ids=record.reported_target_ids,
                evidence_artifacts=evidence,
                error="Submit exactly one analysis.py or analysis.R entrypoint."
                if handoff_error is None
                else f"The handed-in files cannot be graded: {handoff_error}",
            )
        else:
            entrypoint = "analysis.R" if present == ("analysis.R",) else "analysis.py"
            try:
                gate = replay_numerical_program(
                    workspace=workspace,
                    entrypoint=entrypoint,  # type: ignore[arg-type]
                    target_ids=record.reported_target_ids,
                    evidence_artifacts=evidence,
                    executor_limits=LIMITS,
                    analysis_language="python_r",
                    executor_image=None,
                    reporting_interface="v1",
                )
            except Exception as error:  # noqa: BLE001
                session_loss["gate"] = str(error)
                gate = NumericalReplay(
                    status="execution_error",
                    entrypoint=entrypoint,
                    target_ids=record.reported_target_ids,
                    evidence_artifacts=evidence,
                    error=f"scratch/{entrypoint} ended its code-execution session ({lost(error)}): {error}",
                )
        # Every target the task scores, as upstream's grader binds them. One without a reproduced
        # result makes the whole answer unreproduced there (campaign.py: failure_cause_v1).
        bound = {
            target_id: bind_trialeval_numerical_input(
                evaluator_record=record,
                replay=gate,
                expected_evidence=evidence,
                target_id=target_id,
            )
            for target_id in record.target_ids
        }
        missing_targets = [
            target_id
            for target_id, value in bound.items()
            if value.attempt_status != "complete"
        ]
        result = bound[primary_target_id].submitted_result
        interval = getattr(result, "interval", None)
        primary_answer = (
            None
            if result is None or interval is None
            else (result.value, interval.lower, interval.upper)
        )
        reproduced = (
            primary_answer is not None
            and not missing_targets
            and bool(gate.program_artifacts)
        )

        replays = None
        if reproduced:
            try:
                replays = replay_answer_v1(
                    bank=bank,
                    bank_manifest_sha256=config["replay_bank_manifest_sha256"],
                    task_id=task_id,
                    primary_target_id=primary_target_id,
                    workspace=workspace,
                    entrypoint=gate.entrypoint,  # type: ignore[arg-type]
                    source_sha256=saved_source_sha256(gate.program_artifacts),
                    image=IMAGE,
                    limits=LIMITS,
                    interface="v1",
                )
            except Exception as error:  # noqa: BLE001
                # The answer did not survive its replays: no outcomes, and none is run again.
                session_loss["replays"] = f"{lost(error)}: {error}"

    # Nothing a script reports may stop the grader: an answer upstream's scorer cannot represent
    # is scored as a failure, and a replay whose answer drops out of upstream's error mean counts
    # as unanswered (reward.py: score_answer). The same holds for the steps from the score to the
    # rewards: every value written to reward.json is a finite number.
    score, scored_share, scoring_problem = score_answer(record.target, records, replays)
    try:
        rewards = rewards_of(
            score,
            scored_share,
            answered=replays is not None and scoring_problem is None,
            submitted=submitted,
            reproduced=reproduced,
        )
    except (ValueError, ArithmeticError) as error:
        if replays is None:
            raise  # no number of the answer is in these values: a fault of the grader
        scoring_problem = one_line(error)
        rewards = missing_answer(submitted=submitted, reproduced=reproduced)
    write_details(
        {
            "task_id": task_id,
            "rewards": rewards,
            "handoff_error": handoff_error,
            "response_error": response_error,
            "result_captured": result_captured,
            "submission_check": submission_check,
            "session_loss": session_loss,
            "gate": {
                "status": gate.status,
                "entrypoint": gate.entrypoint,
                "error": gate.error,
            },
            "missing_targets": missing_targets,
            "primary_answer": primary_answer,
            "scoring_problem": scoring_problem,
            # Upstream's own score of the replays, before a missing answer is imputed. Its nulls
            # are why it is not in reward.json, where Harbor would average them as 0.
            "upstream_score": score.model_dump(
                include={
                    "answered_share",
                    "normalised_absolute_error",
                    "interval_coverage",
                }
            ),
            "memory_kills": memory_kills(),
            # One entry per replay: its status, and the end of the error.
            "replays": None
            if replays is None
            else [row.model_dump() for row in replays.replays],
        }
    )
    write_rewards(rewards)
    print(json.dumps(rewards, sort_keys=True))


def main() -> int:
    """Grade; a fault of the grader leaves its record, no reward file and a non-zero status."""
    VERIFIER_LOGS.mkdir(parents=True, exist_ok=True)
    try:
        grade()
    except BaseException as error:  # noqa: BLE001
        traceback.print_exc()
        write_details(
            {
                "grader_fault": one_line(error),
                "traceback": traceback.format_exception(error),
            }
        )
        text = f"verify.py raised {one_line(error)}; the trial has no score.\n"
        (VERIFIER_LOGS / "grader_fault.txt").write_text(text)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
