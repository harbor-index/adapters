"""Run one TrialEval task with TrialAgentBench's own agent loop, inside the task container.

Glue around upstream's code, called as upstream's runner (``tools/run/trialeval.py``) calls it:
its parser reads the flags of ``trialagentbench run trialeval``, its loaders read the task from
the participant release slice, its factory builds the model client and ``run_agent`` is the loop.
The model sees nothing this file adds. Code runs through upstream's ``DockerCodeSession``,
answered by the container's ``docker`` stand-in. When the loop returns, the saved analysis
project and the submitted report are copied to /workspace, where the task's verifier reads them.

    python -I runner.py --participant-root DIR --output-dir LOGS <upstream runner's flags>
"""

import json
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

UNSCORED_EXIT_STATUS = 3  # upstream reruns these outcomes instead of scoring them
HANDOFF_DIR = Path("/workspace")
# Upstream's parser requires the executor flags; the executor here is this container.
EXECUTOR_FLAGS = [
    "--expected-executor-image-id",
    "sha256:" + "0" * 64,
    "--expected-executor-environment-sha256",
    "0" * 64,
]


def submission(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the accepted report as the task's ``response.json``, or None.

    ``result_captured`` tells the verifier that ``submit_response`` has rerun the saved script and
    kept its result, so that it grades that result and does not capture a new one.
    """
    if result["status"] != "success" or not isinstance(result["report"], str):
        return None
    payload: dict[str, Any] = {"content": result["report"]}
    submits = [
        turn
        for turn in result["conversation"]
        if turn.get("role") == "tool"
        and turn.get("tool") in {"submit_response", "submit_response_file"}
    ]
    if submits:
        payload["result_captured"] = True
        if (submits[-1].get("args") or {}).get("accept_incomplete") is True:
            payload["accept_incomplete"] = True
    return payload


def check_endpoint() -> None:
    """Stop before the run if the endpoint does not answer from this container; any HTTP status will do."""
    url = os.environ["OPENAI_BASE_URL"]
    try:
        urllib.request.urlopen(url, timeout=30).close()
    except urllib.error.HTTPError:
        pass
    except OSError as error:
        raise SystemExit(
            f"{urllib.parse.urlsplit(url).hostname} does not answer from the task container: name it "
            f"under extra_allowed_hosts in trialagentbench-parity.yaml ({error})"
        ) from error


def main() -> int:
    check_endpoint()
    # Upstream's packages as cut down in the image, then the provider's HTTP client behind them.
    sys.path[:0] = ["/opt/trialagentbench/lib"]
    sys.path.append("/opt/trialagentbench-parity/lib")
    from trialagentbench.adapters import ProviderRouting, close_provider, get_provider
    from trialagentbench.contracts.scoring.trialeval_scores import (
        trialeval_infrastructure_outcome_v1,
    )
    from trialagentbench.execution_policy import TRIALEVAL_RELEASE_BUDGET_V1 as BUDGET
    from trialagentbench.release import load_participant_release
    from trialagentbench.tools.run.trialeval import _parser
    from trialagentbench.trialeval.agent import run_agent
    from trialagentbench.trialeval.data import discover_participant_items
    from trialagentbench.util.experiment_condition import (
        resolve_experiment_condition_v1,
    )
    from trialagentbench_verifier.artifacts.assets import ReleaseAssetScope
    from trialagentbench_verifier.artifacts.io import registered_asset_scope
    from trialagentbench_verifier.assets import read_asset_catalog
    from trialagentbench_verifier.run_contracts import ProviderRetryPolicyV1

    parser = _parser()
    parser.add_argument("--participant-root", type=Path, required=True)
    args = parser.parse_args([*sys.argv[1:], *EXECUTOR_FLAGS])
    (task_id,) = args.task_id
    logs = Path(args.output_dir)
    logs.mkdir(parents=True, exist_ok=True)

    # The calls below follow ``_execute_materialized`` and ``process`` in upstream's runner.
    condition = resolve_experiment_condition_v1(
        condition_id=args.condition_id,
        analysis_language=args.analysis_language,
        request_replicate_id=args.request_replicate_id,
        reasoning_effort=args.reasoning_effort,
        provider_capability_snapshot=args.provider_capability_snapshot,
        provider=args.provider,
        model=args.model,
        openrouter_provider=args.openrouter_provider or None,
        procedure_assistance=args.procedure_assistance,
        reporting_interface=args.reporting_interface,
        maximum_turns_per_step=args.turns,
        tool_choice="auto",
        memory_strategy=args.memory,
        exclude_reasoning=args.exclude_returned_reasoning,
        replay_reasoning=args.replay_returned_reasoning,
    )
    retry = ProviderRetryPolicyV1(
        maximum_attempts=args.provider_max_attempts,
        base_delay_seconds=args.provider_retry_base_delay_seconds,
        unavailability_policy=args.provider_unavailability_policy,
    )
    catalog = read_asset_catalog(
        args.participant_release, expected_sha256=args.expected_sha256
    )
    # Upstream stages the task here and saves the analysis project (scratch/) beside it.
    workspace = Path(tempfile.mkdtemp())
    with registered_asset_scope(
        args.participant_root, ReleaseAssetScope(catalog, (task_id,))
    ):
        participant = load_participant_release(args.participant_root)
        item = discover_participant_items(participant.root, task_ids=(task_id,))[
            task_id
        ]
        provider = get_provider(
            args.model,
            routing=ProviderRouting(
                provider=args.provider, openrouter_provider=args.openrouter_provider
            ),
            send_temperature=not args.omit_temperature,
            decoding_seed=args.decoding_seed,
            reasoning_effort=condition.reasoning.effort,
            exclude_reasoning=condition.reasoning.exclude_from_response,
            replay_reasoning=condition.reasoning.replay_in_context,
            timeout_s=args.request_timeout_seconds,
            retry_policy=retry,
            memory_strategy=condition.memory_strategy,
            request_control=None,
        )
        try:
            result = run_agent(
                item,
                provider,
                max_turns=condition.maximum_turns_per_step,
                temperature=0.0,  # upstream's runner fixes DecodingConfigV1(temperature=0.0)
                max_tokens=args.max_tokens,
                verbose=False,
                provider_log_path=logs / f"{item.item_id}_provider_responses.jsonl",
                conversation_log_path=logs / f"{item.item_id}_conversation.json",
                event_log_path=logs / f"{item.item_id}_events.jsonl",
                executor_limits=BUDGET.code_execution,
                max_elapsed_seconds=float(args.item_watchdog_seconds),
                max_context_chars=BUDGET.maximum_context_characters,
                provider_capability=condition.provider_capability,
                provider_unavailability_policy=retry.unavailability_policy,
                analysis_language=condition.analysis_language,
                procedure_assistance=condition.procedure_assistance,
                reporting_interface=condition.reporting_interface,
                analysis_specification=item.analysis_specification,
                item_workspace=workspace,
            )
        finally:
            close_provider(provider)

    unscored = trialeval_infrastructure_outcome_v1(result.get("failure_type"))
    payload = None
    if not unscored:
        payload = submission(result)
        saved = workspace / "item" / "scratch"
        HANDOFF_DIR.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(HANDOFF_DIR / "scratch", ignore_errors=True)
        if saved.is_dir():
            shutil.copytree(saved, HANDOFF_DIR / "scratch", symlinks=True)
        if payload is not None:
            (HANDOFF_DIR / "response.json").write_text(json.dumps(payload) + "\n")

    usage = [
        turn["usage"]
        for turn in result["conversation"]
        if turn.get("role") == "assistant" and isinstance(turn.get("usage"), dict)
    ]
    names = ("prompt_tokens", "completion_tokens", "cached_tokens")
    summary = {
        "status": result["status"],
        "failure_type": result.get("failure_type"),
        "turns_used": result["turns_used"],
        "usage": {name: sum(row.get(name) or 0 for row in usage) for name in names},
        "response_written": payload is not None,
        "condition_provenance": result["condition_provenance"],
    }
    print(json.dumps(summary))
    return UNSCORED_EXIT_STATUS if unscored else 0


if __name__ == "__main__":
    raise SystemExit(main())
