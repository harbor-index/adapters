"""Harbor trial directories for aggregation tests.

Each trial is built from a real Harbor 0.27.0 result.json (fixtures/, from a Docker oracle run of
agentif-160, home paths replaced), changed only where a test needs it, and validated with Harbor's
own TrialResult model before it is written. Verifier files come from real verifier runs.
"""

from __future__ import annotations

import copy
import json
import traceback
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harbor.models.trial.result import ExceptionInfo, TrialResult

TEMPLATE = json.loads((Path(__file__).parent / "fixtures" / "harbor-0.27.0-trial-result.json").read_text())
T0 = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def exception_info(exc: BaseException, override=None) -> dict:
    try:
        raise exc
    except BaseException as raised:  # noqa: BLE001 - we want the traceback of any exception
        info = ExceptionInfo.from_exception(raised, override_error_policy=override)
        info.exception_traceback = "".join(traceback.format_exception(raised))[-400:]
    return json.loads(info.model_dump_json())


def make_trial(
    job: Path,
    task_id: str,
    verify_run: dict | None = None,
    *,
    suffix: str = "a",
    exception: BaseException | None = None,
    override=None,
    agent: str = "oracle",
    finished: bool = True,
    rewards: dict | None | str = "from_verifier",
    result_task: str | None = None,
    prediction: dict | None = None,
    order: int = 0,
) -> Path:
    """Write <job>/<task_id>__<suffix>/ like Harbor does.

    verify_run: the output of test_negative_controls.verify (record, reward) for this task, or None
    when the verifier never ran. rewards: what Harbor recorded (default: the verifier's reward.json).
    """
    trial_name = f"{task_id}__{suffix}"
    trial = job / trial_name
    (trial / "agent").mkdir(parents=True)
    data = copy.deepcopy(TEMPLATE)
    task = result_task or task_id
    data.update(
        task_name=f"thu-keg/{task}",
        trial_name=trial_name,
        trial_uri=f"file:///repo/{job.name}/{trial_name}",
        task_id={"path": f"datasets/agentif/{task}"},
        source="agentif",
    )
    data["config"]["task"].update(path=f"datasets/agentif/{task}", source="agentif")
    data["config"]["trial_name"] = trial_name
    data["agent_info"]["name"] = agent
    data["agent_execution"]["finished_at"] = (T0 + timedelta(seconds=order)).isoformat()
    if rewards == "from_verifier":
        rewards = (verify_run or {}).get("reward")
    data["verifier_result"] = {"rewards": rewards} if rewards is not None else None
    data["exception_info"] = exception_info(exception, override) if exception else None
    if not finished:
        data["finished_at"] = None
    TrialResult.model_validate(data)  # what Harbor itself would accept
    (trial / "result.json").write_text(json.dumps(data, indent=2))
    (trial / "config.json").write_text(json.dumps(data["config"], indent=2))
    if verify_run is not None:
        (trial / "verifier").mkdir()
        if verify_run.get("record") is not None:
            (trial / "verifier" / "agentif_result.json").write_text(json.dumps(verify_run["record"]))
        if verify_run.get("reward") is not None:
            (trial / "verifier" / "reward.json").write_text(json.dumps(verify_run["reward"]))
    if prediction is not None:
        (trial / "agent" / "prediction.json").write_text(json.dumps(prediction))
    return trial
