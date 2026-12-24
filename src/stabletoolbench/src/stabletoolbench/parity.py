"""One CoT@1 trial, sharing the pinned search algorithm across both transports.

This is an execution entry point, not a parity result or a replacement grader.
The source checkout is read with git show at REVISION, never from its worktree.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import threading
from uuid import uuid4
from types import SimpleNamespace
from urllib.request import Request, urlopen

from .adapter import REVISION, TASKS, definitions, native_wrapper, save_json, upstream_text
from .runtime import (Budget, InfrastructureFailure, MODEL_TIMEOUT_SEC, TOOL_TIMEOUT_SEC,
                      TRIAL_TIMEOUT_SEC, bind_requests, cli_deadline, failure_kind, guarded_step)


def load_chain(repo):
    """Execute unchanged class bodies and prompts; omit unused training imports."""
    from termcolor import colored

    ns = {"deepcopy": deepcopy, "colored": colored}
    prefix = "toolbench/inference/"
    for path, names in [
        ("Downstream_tasks/base_env.py", ["base_env"]),
        ("Algorithms/base_search.py", ["base_search_method"]),
        ("Tree/Tree.py", ["my_tree", "tree_node"]),
    ]:
        exec(definitions(upstream_text(repo, prefix + path), names), ns)
    exec(upstream_text(repo, prefix + "Prompts/ReAct_prompts.py"), ns)
    source = upstream_text(repo, prefix + "Algorithms/single_chain.py")
    exec(definitions(source, ["single_chain"]), ns)
    return ns["single_chain"], hashlib.sha256(source.encode()).hexdigest()


def validate_message(message):
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise ValueError("Expected an assistant message")
    if message.get("content") is not None and not isinstance(message["content"], str):
        raise ValueError("Expected text or null content")
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list):
        raise ValueError("Expected a list of tool calls")
    for call in calls:
        if (not isinstance(call, dict) or not isinstance(call.get("id"), str)
                or not isinstance(call.get("function"), dict)
                or not isinstance(call["function"].get("name"), str)
                or not isinstance(call["function"].get("arguments"), str)):
            raise ValueError("Expected named tool calls with serialized arguments and IDs")
    return calls


class ToolIO:
    """A copyable native search state over a shared, irreversible tool session."""
    def __init__(self, metadata, turn, budget=None):
        self.task_description = metadata["task_description"]
        self.input_description = metadata["query"]
        self.functions = metadata["tools"]
        self.success = 0
        self.budget = budget or Budget()
        self.session = SimpleNamespace(turn=turn, replies=[], position=0, tool_calls=0,
                                       requested_tool_calls=0, observation_codes={})

    def __deepcopy__(self, memo):
        copy = object.__new__(type(self))
        copy.__dict__ = self.__dict__.copy()
        return copy

    def prepare(self, message):
        self.budget.remaining()
        calls = validate_message(message)
        self.session.requested_tool_calls += len(calls)
        self.session.replies = self.session.turn(deepcopy(message))
        self.budget.remaining()
        self.session.position = 0
        if len(self.session.replies) != len(calls):
            raise ValueError("Tool transport returned an incomplete turn")

    def step(self, action_name, action_input):
        reply = self.session.replies[self.session.position]
        self.session.position += 1
        self.session.tool_calls += 1
        code = reply["code"]
        self.session.observation_codes[str(code)] = self.session.observation_codes.get(str(code), 0) + 1
        if code == 3:
            self.success = 1
        return reply["observation"], code

    def check_success(self):
        return self.success

    def to_json(self):
        return {}


class ChatCompletions:
    """The same explicit OpenAI-compatible request on original and Harbor sides.

    Upstream ChatGPTFunction rejects non-gpt model names. This transport supports
    the proposed DeepSeek model without changing the search or prompt templates.
    There are no automatic retries or hidden model calls.
    """
    def __init__(self, model, base_url, api_key, cancel=None):
        if not model or not base_url or not api_key:
            raise ValueError("Set STB_AGENT_MODEL, STB_AGENT_BASE_URL and STB_AGENT_KEY")
        self.model, self.base_url, self.api_key = model, base_url.rstrip("/"), api_key
        self.cancel = cancel or threading.Event()
        self.budget = Budget()
        self.calls = 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.settings = {"temperature": 0, "max_tokens": 1024,
                         "frequency_penalty": 0, "presence_penalty": 0,
                         "thinking": {"type": "disabled"}}

    def change_messages(self, messages):
        self.messages = messages

    def parse(self, tools, process_id):
        if self.cancel.is_set():
            raise InterruptedError("Trial cancelled")
        messages = [{k: v for k, v in m.items() if k not in ("valid", "function_call")}
                    for m in self.messages if m.get("valid") is not False]
        body = {"model": self.model, "messages": messages, "tools": tools, **self.settings}
        request = Request(self.base_url + "/chat/completions",
                          data=json.dumps(body).encode(), headers={
                              "Content-Type": "application/json",
                              "Authorization": "Bearer " + self.api_key})
        self.calls += 1
        try:
            with urlopen(request, timeout=self.budget.cap(MODEL_TIMEOUT_SEC)) as response:
                data = json.load(response)
            self.budget.remaining()
        except InfrastructureFailure:
            raise
        except Exception as exc:
            # Do not persist provider responses, endpoints or credentials on failure.
            raise InfrastructureFailure("provider_request") from None
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise InfrastructureFailure("provider_protocol") from None
        for key in self.usage:
            self.usage[key] += data.get("usage", {}).get(key, 0)
        try:
            validate_message(message)
        except ValueError:
            # A malformed model action ends this attempt as a scored model error.
            return {"role": "assistant", "content": "Invalid tool-call format"}, -1, 0
        return message, 0, data.get("usage", {}).get("total_tokens", 0)


class TurnModel:
    def __init__(self, model, io):
        self.model, self.io = model, io

    def change_messages(self, messages):
        self.model.change_messages(messages)

    def parse(self, **kwargs):
        self.io.budget.remaining()
        message, code, tokens = self.model.parse(**kwargs)
        self.io.budget.remaining()
        # The upstream converter treats the presence of this legacy key as
        # a function call, even when a tool_calls response sets it to null.
        if isinstance(message, dict) and message.get("function_call") is None:
            message.pop("function_call", None)
        self.io.prepare(message)
        return message, code, tokens


def run_trial(repo, model, io, output, side, query_id):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    chain_class, digest = load_chain(repo)
    model.budget = io.budget
    chain = chain_class(TurnModel(model, io), io, process_id=1)
    record = {"side": side, "query_id": query_id, "attempt_id": str(uuid4()), "upstream_revision": REVISION,
              "algorithm_sha256": digest, "method": "CoT@1", "chain_depth_limit": 50,
              "model": model.model, "decoding": model.settings,
              "observation_limit_chars": 1024, "stop_reason": "running",
              "execution_status": "running", "failure_kind": None,
              "budgets_sec": {"trial": TRIAL_TIMEOUT_SEC, "model": MODEL_TIMEOUT_SEC,
                              "simulator": TOOL_TIMEOUT_SEC}}
    save_json(output / "run.tmp.json", record)
    (output / "run.tmp.json").replace(output / "run.json")
    try:
        chain.start(single_chain_max_step=50, pass_at=1, answer=1)
        node = chain.terminal_node[-1]
        record["stop_reason"] = (
            "finish_give_up" if node.observation_code == 4 else
            "terminal" if node.is_terminal else
            "max_depth" if node.get_depth() >= 50 else "model_error")
        record["execution_status"] = "completed"
        raw = chain.to_json(answer=True, process=True)
        raw["answer_generation"]["query"] = io.input_description
        # Same native converter input filename convention as qa_pipeline.
        save_json(output / f"{query_id}_CoT@1.json", raw)
        save_json(output / "answer.json", {"query_id": query_id, "raw": raw,
                                           "infrastructure_failure": None, "attempt_id": record["attempt_id"]})
    except BaseException as exc:
        cancelled = isinstance(exc, InterruptedError) or getattr(model, "cancel", threading.Event()).is_set()
        record["stop_reason"] = "cancelled" if cancelled else "execution_error"
        record["execution_status"] = "infrastructure_failure"
        record["failure_kind"] = (getattr(model, "failure_kind_override", None)
                                  or ("controller_cancelled" if cancelled else failure_kind(exc)))
        record["error_type"] = type(exc).__name__
        raise
    finally:
        node = getattr(chain, "tree", None)
        node = node.root if node is not None else None
        while node is not None and node.children:
            node = node.children[-1]
        complete = record["stop_reason"] not in ("execution_error", "cancelled")
        record.update(final_depth=node.get_depth() if node else 0,
                      model_calls=model.calls, completed_model_turns=chain.query_count,
                      tool_calls=io.session.tool_calls if complete else None,
                      completed_tool_nodes=io.session.tool_calls,
                      requested_tool_calls=io.session.requested_tool_calls,
                      counts_complete=complete, usage=model.usage,
                      observation_codes=io.session.observation_codes)
        save_json(output / "run.tmp.json", record)
        (output / "run.tmp.json").replace(output / "run.json")
    return record


def native_io(repo, task_dir):
    """Original upstream wrapper, with the same checked task tool definitions."""
    task = Path(task_dir)
    query = json.loads((task / "environment/broker/query.json").read_text())
    if query["query_id"] not in TASKS:
        raise ValueError("Only the five proposed tasks are supported")
    url = os.environ.get("STB_MIRROR_URL", "")
    if not url.rstrip("/").endswith("/virtual"):
        raise ValueError("Set STB_MIRROR_URL to the MirrorAPI /virtual service")
    ns = {}
    exec(native_wrapper(repo), ns)
    tools = str(task.resolve() / "environment/broker/tools")
    selected = ns["contain"]([ns["standardize"](x["tool_name"]) for x in query["api_list"]],
                             ns["get_white_list"](tools))
    args = SimpleNamespace(tool_root_dir=tools, toolbench_key="", rapidapi_key="",
                           use_rapidapi_key=False, api_customization=False,
                           max_observation_length=1024, observ_compress_method="truncate")
    env = ns["rapidapi_wrapper"](query, [[x["standard_tool_name"], x["description"]]
                                       for x in selected], None, args, process_id=1)
    env.service_url = url
    budget = Budget()
    bind_requests(env, budget)

    def turn(message):
        replies = []
        for call in validate_message(message):
            fn = call["function"]
            observation, code = guarded_step(env, fn["name"], fn["arguments"], budget)
            replies.append({"observation": observation, "code": code})
        return replies

    metadata = {"query": query["query"], "task_description": env.task_description,
                "tools": env.functions}
    return ToolIO(metadata, turn, budget), query["query_id"]


def main():
    parser = argparse.ArgumentParser(description="Run one original-side CoT@1 parity trial")
    parser.add_argument("--upstream-dir", type=Path, required=True)
    parser.add_argument("--task-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    model = ChatCompletions(os.getenv("STB_AGENT_MODEL"), os.getenv("STB_AGENT_BASE_URL"),
                            os.getenv("STB_AGENT_KEY"))
    io, query_id = native_io(args.upstream_dir, args.task_dir)
    with cli_deadline(io.budget):
        run_trial(args.upstream_dir, model, io, args.output_dir, "original", query_id)


if __name__ == "__main__":
    main()
