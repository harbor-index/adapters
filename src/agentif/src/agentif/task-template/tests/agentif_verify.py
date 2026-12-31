#!/usr/bin/env python3
"""AgentIF verifier.

Scores one response with the unmodified upstream evaluator
(code4eval/1.evaluation_api.py at THU-KEG/AgentIF@1a117691). This file only:

1. reads the response the agent left at /workspace/response.txt,
2. calls upstream ``process_item`` with the pinned judge settings,
3. refuses to write a reward when the judge failed on any constraint,
4. writes the per-task reward and the full upstream result for pooled aggregation.

Upstream excludes judge failures (judge_null / judge_unparsed / not_evaluated) from both
numerator and denominator. Here they end the trial as a verifier error instead, so they are
never silently dropped from a Harbor job. Every other outcome, including "not applicable"
constraints, checker code errors and the data-driven "judge_unparsed" of condition-only
constraints (see is_condition_only), follows upstream exactly.

Two things are added around upstream, neither of which changes a score:

- A trial whose oracle was missing (solve.sh left ORACLE_MISSING_MARKER) is refused, so it
  can never pass, even on the tasks where upstream accepts the empty reply.
- Every conditional judge reply is recorded and classified (see ConditionReplies). Upstream
  treats any reply without "YES" as "condition not met", so an empty or unparsable reply to a
  YES/NO condition silently drops the constraint. Those cases are counted, not changed.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import sys
from pathlib import Path

# Judge failure reasons that upstream excludes from scoring. Here they are evaluation errors.
JUDGE_ERROR_REASONS = frozenset({"judge_null", "judge_unparsed", "not_evaluated", "unknown"})
EXIT_EVALUATION_ERROR = 3  # same code upstream uses for JUDGE_UNAVAILABLE
ORACLE_MISSING_MARKER = Path("/workspace/agentif-oracle-missing")
HARBOR_REWARD_KEYS = ("reward", "csr", "isr_applicable", "prediction_null")


def load_upstream(code_dir: Path):
    """Import upstream 1.evaluation_api.py (its file name is not importable by name)."""
    sys.path.insert(0, str(code_dir))  # upstream does `from model import APIModel`
    spec = importlib.util.spec_from_file_location(
        "agentif_upstream_evaluation_api", code_dir / "1.evaluation_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def judge_args(judge: dict, api_key: str, base_url: str, cache_path: Path) -> argparse.Namespace:
    """The `args` global upstream's process_item / llm_checker read.

    Mirrors what batch_eval.py passes to 1.evaluation_api.py for this judge config.
    judge_timeout is not passed by batch_eval, so the upstream default (600) applies.
    """
    effort = judge["reasoning_effort"]
    return argparse.Namespace(
        llm_backbone=judge["backbone"],
        llm_url=base_url,
        api_key=api_key,
        temperature=float(judge["temperature"]),
        max_tokens=int(judge["max_tokens"]),
        reasoning_effort=None if effort == "none" else effort,
        judge_timeout=600.0,
        cache=str(cache_path),
    )


def read_response(path: Path) -> tuple[str, bool]:
    """Return (content, file_present).

    The upstream prediction stage strips every model output before saving it, so the response
    is stripped here too. A missing or empty file is the upstream "no model output" case and
    is scored as the empty response "".
    """
    if not path.is_file():
        return "", False
    return path.read_text(encoding="utf-8", errors="replace").strip(), True


def needs_judge(reference: dict) -> bool:
    return any(
        step["type"] in ("llm", "llm_conditional_check")
        for constraint in reference["constraints"]
        for step in constraint["evaluation"]
    )


def is_condition_only(constraint: dict) -> bool:
    """True for constraints whose evaluation chain is a lone llm_conditional_check.

    Upstream has 12 of these. When the condition holds, upstream's process_item has no scoring
    step left, so it looks for "YES"/"NO" in the *model's reply* and otherwise records
    "judge_unparsed". That label comes from the data, not from a judge failure (a failed
    condition call is recorded as judge_null or condition_not_met), so it is kept exactly as
    upstream scores it instead of being raised as an evaluation error.
    """
    return [step["type"] for step in constraint["evaluation"]] == ["llm_conditional_check"]


def judge_errors(result: dict) -> list[dict]:
    errors = []
    for constraint in result["constraints"]:
        reason = constraint.get("null_reason")
        if "score" not in constraint:
            errors.append({"id": constraint.get("id"), "reason": "not_evaluated"})
        elif constraint["score"] is None and reason in JUDGE_ERROR_REASONS:
            if reason == "judge_unparsed" and is_condition_only(constraint):
                continue
            errors.append({"id": constraint.get("id"), "reason": reason})
    return errors


def classify_condition_reply(reply: str | None) -> str:
    """How upstream's conditional check reads a judge reply, split more finely for reporting.

    Upstream: None -> judge_null (a judge failure here); "YES" anywhere -> condition holds;
    anything else -> condition_not_met. "no" is a clean NO; "empty" and "other" (e.g. "MAYBE")
    are also condition_not_met upstream, but they are not answers to a YES/NO question.
    """
    if reply is None:
        return "none"
    if "YES" in reply:
        return "yes"
    if not reply.strip():
        return "empty"
    if "NO" in reply:
        return "no"
    return "other"


class ConditionReplies:
    """Records the judge's reply to every llm_conditional_check during upstream process_item.

    It wraps the module-level upstream ``llm_checker`` (process_item looks it up at call time)
    and returns exactly what upstream returned, so scoring is unchanged. Calls are matched to
    constraints by the identity of the prompt object, which process_item passes through from
    the constraint's ``exec`` field.
    """

    def __init__(self, upstream, vert: dict):
        self.upstream = upstream
        self.original = upstream.llm_checker
        self.owner: dict[int, list[int]] = {}
        for j, constraint in enumerate(vert["constraints"]):
            for step in constraint["evaluation"]:
                if step["type"] == "llm_conditional_check":
                    self.owner.setdefault(id(step["exec"]), []).append(j)
        self.vert = vert
        self.calls: list[dict] = []

    def __enter__(self):
        original = self.original

        def recording_llm_checker(model, response, prompt, llm_checker_type="llm"):
            out = original(model, response, prompt, llm_checker_type=llm_checker_type)
            if llm_checker_type == "llm_conditional_check":
                owners = self.owner.get(id(prompt)) or []
                j = owners.pop(0) if owners else None
                self.calls.append(
                    {
                        "constraint_index": j,
                        "constraint_id": None if j is None else self.vert["constraints"][j].get("id"),
                        "reply_class": classify_condition_reply(out),
                        "reply": None if out is None else out[:300],
                    }
                )
            return out

        self.upstream.llm_checker = recording_llm_checker
        return self

    def __exit__(self, *exc):
        self.upstream.llm_checker = self.original

    def summary(self) -> dict:
        counts = {key: 0 for key in ("yes", "no", "empty", "other", "none")}
        for call in self.calls:
            counts[call["reply_class"]] += 1
        return {
            "counts": counts,
            # Constraints upstream dropped as condition_not_met although the judge gave no clean
            # NO. Scored as upstream does; flagged for review pending the team's policy.
            "ambiguous": [c for c in self.calls if c["reply_class"] in ("empty", "other")],
            "calls": self.calls,
        }


def task_reward(report: dict, result: dict) -> dict[str, float | int]:
    """Per-task metrics. All values numeric so Harbor accepts reward.json.

    reward = this instruction's ISR: 1 when it has at least one scored constraint and all of
    them pass. Upstream drops an instruction with no scored constraints from the ISR
    denominator; that case is flagged with isr_applicable = 0 so pooled aggregation can do
    the same. Harbor's mean of `reward` is therefore NOT the official ISR when any task has
    isr_applicable = 0 -- use `agentif-aggregate` for the official pooled CSR / ISR.
    """
    csr = report["CSR"]
    isr = report["ISR"]
    unscored = [c for c in result["constraints"] if c.get("score") is None]
    reasons = [c.get("null_reason") for c in unscored]
    return {
        "reward": int(isr["total"] == 1 and isr["correct"] == 1),
        "isr_applicable": int(isr["total"]),
        "csr": csr["correct"] / csr["total"] if csr["total"] else 0.0,
        "scored_constraints": csr["total"],
        "passed_constraints": csr["correct"],
        "total_constraints": len(result["constraints"]),
        "not_applicable_constraints": reasons.count("condition_not_met"),
        "code_error_constraints": reasons.count("code_error"),
        "condition_only_unparsed_constraints": sum(
            1 for c in unscored if c.get("null_reason") == "judge_unparsed" and is_condition_only(c)
        ),
        "prediction_null": int(bool(result.get("prediction_null"))),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", type=Path, default=Path("/tests/reference.json"))
    parser.add_argument("--judge", type=Path, default=Path("/tests/judge.json"))
    parser.add_argument("--code-dir", type=Path, default=Path("/tests/code4eval"))
    parser.add_argument("--response", type=Path, default=Path("/workspace/response.txt"))
    parser.add_argument("--log-dir", type=Path, default=Path("/logs/verifier"))
    parser.add_argument("--oracle-marker", type=Path, default=ORACLE_MISSING_MARKER)
    parser.add_argument("--api-key", default=None, help="default: $OPENAI_API_KEY")
    parser.add_argument("--base-url", default=None, help="default: $OPENAI_BASE_URL or the judge config")
    ns = parser.parse_args()

    ns.log_dir.mkdir(parents=True, exist_ok=True)
    reference = json.loads(ns.reference.read_text(encoding="utf-8"))
    judge = json.loads(ns.judge.read_text(encoding="utf-8"))
    api_key = ns.api_key if ns.api_key is not None else os.environ.get("OPENAI_API_KEY", "")
    base_url = ns.base_url or os.environ.get("OPENAI_BASE_URL") or judge["base_url"]
    meta = reference.get("_harbor", {})
    record = {"task": meta.get("task_name"), "upstream_index": meta.get("upstream_index")}

    def fail(status: str, detail) -> int:
        record.update(status=status, detail=detail)
        (ns.log_dir / "agentif_result.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"AGENTIF_EVALUATION_ERROR: {status}: {detail}", file=sys.stderr)
        return EXIT_EVALUATION_ERROR

    if ns.oracle_marker.exists():
        return fail(
            "oracle_missing",
            "solve.sh had no oracle reply for this task (oracle/README.md); a missing oracle is never scored",
        )

    if needs_judge(reference):
        if not api_key.strip():
            return fail("judge_key_missing", "this task has LLM-judged constraints; set OPENAI_API_KEY")
    elif not api_key.strip():
        # Upstream builds its judge client for every instruction, and the OpenAI SDK refuses an
        # empty key. This task has only code checks, so no judge request can be made.
        api_key = "unused-code-checks-only"

    content, present = read_response(ns.response)
    record["response_file_present"] = present

    upstream = load_upstream(ns.code_dir)
    upstream.setup_logging(str(ns.log_dir / "evaluation_logs"))
    upstream.args = judge_args(judge, api_key, base_url, ns.log_dir / "judge_cache.pkl")

    vert = copy.deepcopy(reference)
    vert.pop("_harbor", None)
    vert["output"] = {"content": content}
    replies = ConditionReplies(upstream, vert)
    try:
        with replies:
            result = upstream.process_item(vert)
    except upstream.JudgeUnavailableError as exc:
        record["condition_replies"] = replies.summary()
        return fail("judge_unavailable", str(exc)[:500])
    record["condition_replies"] = replies.summary()

    errors = judge_errors(result)
    if errors:
        record["result"] = result
        return fail("judge_error", errors)

    report = upstream.compute_accuracy([result])
    rewards = task_reward(report, result)
    record.update(status="scored", rewards=rewards, result=result, accuracy=report)
    (ns.log_dir / "agentif_result.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Harbor averages every reward.json key across a job, so only per-task metrics go there; the
    # constraint counts stay in agentif_result.json.
    harbor_rewards = {key: rewards[key] for key in HARBOR_REWARD_KEYS}
    (ns.log_dir / "reward.json").write_text(json.dumps(harbor_rewards), encoding="utf-8")
    print(json.dumps(rewards))
    return 0


if __name__ == "__main__":
    sys.exit(main())
