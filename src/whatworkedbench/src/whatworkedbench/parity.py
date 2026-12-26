"""Shared four-tool model loop. Only the transport to the episode differs."""

import asyncio
import hashlib
import json
import os
import time

from .calculator import calculate, calculator_image


def tool(name, description, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


TOOLS = [
    tool("status", "Show observations, credits and time remaining.", {}),
    tool(
        "observe_many",
        "Measure a batch of binary masks.",
        {"masks": {"type": "array", "items": {"type": "string"}}},
        ["masks"],
    ),
    tool(
        "calculate_python",
        "Run Python with observations (a list of mask and utility records). Print results. Each call is isolated.",
        {"code": {"type": "string"}},
        ["code"],
    ),
    tool(
        "submit_diagnosis",
        "Submit exactly one of a complete JSON mask-to-utility mapping or an estimator. This ends the episode.",
        {
            "predictions_json": {"type": "string"},
            "estimator": {"type": "string", "enum": ["ridge_main", "ridge_pair"]},
        },
    ),
]


def prompt_hash(messages):
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False).encode()).hexdigest()


class ToolRejected(ValueError):
    """Invalid model input. Infrastructure errors must abort the run."""


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return dict(pairs)


def parse_call(name, arguments):
    args = json.loads(arguments, object_pairs_hook=unique)
    if not isinstance(args, dict):
        raise TypeError("Expected a JSON object")
    if name == "status" and not args:
        return "status", None
    if name == "observe_many" and set(args) == {"masks"}:
        return "observe", args["masks"]
    if (
        name == "calculate_python"
        and set(args) == {"code"}
        and isinstance(args["code"], str)
    ):
        return "calculate", args["code"]
    if name == "submit_diagnosis":
        if set(args) == {"predictions_json"}:
            table = args["predictions_json"]
            if isinstance(table, str):
                args["predictions_json"] = json.loads(table, object_pairs_hook=unique)
            return "submit", args
        if set(args) == {"estimator"} and args["estimator"] in (
            "ridge_main",
            "ridge_pair",
        ):
            return "submit", args
    raise ValueError("Unknown tool or invalid arguments")


async def invoke(function, dispatch):
    try:
        action, value = parse_call(function["name"], function["arguments"])
        if (
            action != "calculate"
            and len(json.dumps(value, allow_nan=False).encode()) > 65536
        ):
            raise ValueError("Invalid request length")
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise ToolRejected(str(exc)) from exc
    if action == "calculate":
        receipt = await dispatch("calculate", None)
        result = await calculate(value, receipt["observations"])
        # Include the elapsed calculation time in the response to the agent.
        return {**await dispatch("status", None), **result}
    return await dispatch(action, value)


async def complete(**kwargs):
    from litellm import acompletion

    # The optional reasoning setting must be the same on both sides.
    # Providers without this parameter keep their own default behavior.
    effort = os.getenv("WWB_REASONING_EFFORT")
    thinking = os.getenv("WWB_THINKING")
    options = {}
    if effort:
        options["reasoning_effort"] = effort
    if thinking:
        if thinking not in ("enabled", "disabled"):
            raise ValueError("WWB_THINKING must be enabled or disabled")
        options["thinking"] = {"type": thinking}
    if options:
        kwargs["extra_body"] = options
    return await acompletion(**kwargs)


async def run_episode(model, messages, dispatch):
    """Return diagnostics without including a transcript, labels or model secrets."""
    max_tokens = int(os.getenv("WWB_MAX_TOKENS", "32768"))
    if max_tokens < 1:
        raise ValueError("WWB_MAX_TOKENS must be a positive integer")
    temperature = float(os.getenv("WWB_TEMPERATURE", "0"))
    if not 0 <= temperature <= 2:
        raise ValueError("WWB_TEMPERATURE must be between 0 and 2")
    image = calculator_image()
    state = await dispatch("status", None)
    deadline = time.monotonic() + state["remaining"]
    history = list(messages)
    available = TOOLS
    # Some providers only support named tool choice in non-thinking mode.
    request_submission = os.getenv("WWB_SUBMIT_ON_EXHAUSTION") == "1"
    exhausted = False
    report = {
        "instance": state["instance"],
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "reasoning_effort": os.getenv("WWB_REASONING_EFFORT"),
        "thinking": os.getenv("WWB_THINKING"),
        "submit_on_exhaustion": request_submission,
        "submission_format_turns": [],
        "truncated_turns": [],
        "prompt_sha256": prompt_hash(messages),
        "calculator_image": image,
        "status": "turn_limit",
        "tools": [],
        "turns": 0,
    }
    timer = asyncio.timeout(state["remaining"])
    try:
        async with timer:
            for turn in range(1, 65):
                report["turns"] = turn
                options = {}
                if request_submission and exhausted:
                    # No new measurements or computations are possible. Select
                    # only the response format. The model must supply all
                    # arguments and the episode still validates the submission.
                    options["tool_choice"] = {
                        "type": "function",
                        "function": {"name": "submit_diagnosis"},
                    }
                    report["submission_format_turns"].append(turn)
                response = await complete(
                    model=model,
                    messages=list(history),
                    tools=available,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    num_retries=0,
                    timeout=max(0.01, deadline - time.monotonic()),
                    **options,
                )
                usage = getattr(response, "usage", None)
                if usage is not None:
                    for key, n in (
                        ("n_input_tokens", usage.prompt_tokens),
                        ("n_output_tokens", usage.completion_tokens),
                    ):
                        report[key] = report.get(key, 0) + n
                choice = response.choices[0]
                report["finish_reason"] = choice.finish_reason
                if choice.finish_reason == "length":
                    report["truncated_turns"].append(turn)
                message = choice.message.model_dump(exclude_none=True)
                history.append(message)
                calls = message.get("tool_calls")
                if not calls:
                    report["status"] = "no_submission"
                    return report
                for call in calls:
                    function = call["function"]
                    entry = {"name": function["name"]}
                    report["tools"].append(entry)
                    try:
                        result = await invoke(function, dispatch)
                    except ToolRejected as exc:
                        entry["rejected"] = True
                        # A rejected action still needs a timed receipt. Status
                        # reads the live counters without resetting the episode.
                        if str(exc) == "Time budget exhausted":
                            raise
                        result = {
                            **await dispatch("status", None),
                            "error": str(exc)[:256],
                        }
                    if result.get("calculations_remaining") == 0:
                        # The episode still enforces its own counter, including
                        # multiple calls from the same assistant turn.
                        available = [
                            t
                            for t in TOOLS
                            if t["function"]["name"] != "calculate_python"
                        ]
                        result["available_tools"] = [
                            t["function"]["name"] for t in available
                        ]
                        result["calculation_limit"] = (
                            "No more calculations are available."
                        )
                    if result.get("credits_remaining") == 0:
                        exhausted = result.get("calculations_remaining") == 0
                        result["measurement_limit"] = (
                            "Only previously measured masks can be observed."
                        )
                    if result.get("closed"):
                        report.update(
                            status="submitted",
                            credits_remaining=result["credits_remaining"],
                            estimator=result.get("estimator"),
                        )
                        return report
                    history.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": json.dumps(result, allow_nan=False),
                        }
                    )
    except ToolRejected as exc:
        # Either the action or the follow-up status can cross the deadline.
        if str(exc) != "Time budget exhausted":
            raise
        report["status"] = "time_limit"
    except TimeoutError:
        if not timer.expired():
            raise
        report["status"] = "time_limit"
    return report
