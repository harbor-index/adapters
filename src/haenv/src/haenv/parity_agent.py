"""Harbor parity agent for HAEnv M2 diagnosis tasks.

Mirrors upstream `haenv.interaction.query.gated.solve_gated_round`:
- Fetches upstream QUERY_SYSTEM, rendered question, and OpenAI tool definitions
  from the isolated `ehr-server` sidecar (`GET /specs`).
- Runs an OpenAI-compatible function-calling loop (up to max_rounds=32,
  max_calls=256), dispatching each tool call (and batching multiple `order_test`
  calls in one assistant turn into a single purchase round) to `POST /tool`.
- Writes the model's final answer text to `/workspace/answer.json`.

Usage (from adapters repo root):
  PYTHONPATH="$PWD/src/haenv/src" harbor run \\
    -p datasets/haenv \\
    -a haenv.parity_agent:HAEnvParityAgent \\
    -m openai/gpt-5-mini
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shlex
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext


class HAEnvParityAgent(BaseAgent):
    """Thin Harbor agent matching upstream HAEnv's query + budgeted workup loop."""

    def __init__(
        self,
        *args: Any,
        max_rounds: int = 32,
        max_calls: int = 256,
        temperature: float | None = 0.0,
        max_tokens: int = 16384,
        reasoning_effort: str | None = None,
        request_timeout_sec: int = 300,
        api_base: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._max_rounds = int(max_rounds)
        self._max_calls = int(max_calls)
        self._temperature = temperature
        self._max_tokens = int(max_tokens)
        self._reasoning_effort = reasoning_effort
        self._request_timeout_sec = int(request_timeout_sec)
        self._api_base = api_base

    @staticmethod
    def name() -> str:
        return "haenv-parity-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    def _resolve_endpoint(self) -> tuple[str, str, str]:
        if not self.model_name:
            raise RuntimeError("model_name is required for HAEnvParityAgent")

        model = self.model_name
        base_url = (
            self._api_base
            or getattr(self, "base_url", None)
            or getattr(self, "_base_url", None)
            or os.environ.get("HAENV_PARITY_BASE_URL")
            or ""
        ).strip()

        if os.environ.get("OPENROUTER_API_KEY") and (
            not base_url or "openrouter.ai" in base_url
        ):
            api_key = os.environ["OPENROUTER_API_KEY"]
            url = (base_url or "https://openrouter.ai/api/v1/chat/completions").rstrip("/")
            if not url.endswith("/chat/completions"):
                url += "/chat/completions"
            return url, api_key, model

        if os.environ.get("OPENAI_API_KEY"):
            api_key = os.environ["OPENAI_API_KEY"]
            url = (base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
            if not url.endswith("/chat/completions"):
                url += "/chat/completions"
            if model.startswith("openai/"):
                model = model.removeprefix("openai/")
            return url, api_key, model

        if os.environ.get("GOOGLE_API_KEY"):
            api_key = os.environ["GOOGLE_API_KEY"]
            url = (
                base_url
                or "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            ).rstrip("/")
            if not url.endswith("/chat/completions"):
                url += "/chat/completions"
            if model.startswith("google/") or model.startswith("gemini/"):
                model = model.split("/", 1)[1]
            return url, api_key, model

        raise RuntimeError(
            "HAEnvParityAgent requires OPENROUTER_API_KEY, OPENAI_API_KEY, or GOOGLE_API_KEY"
        )

    def _chat(
        self,
        url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": self._max_tokens,
        }
        if self._temperature is not None:
            body["temperature"] = self._temperature
        if self._reasoning_effort and "openrouter.ai" in url:
            body["reasoning"] = {"effort": self._reasoning_effort}
        if tools and tool_choice != "none":
            body["tools"] = [{"type": "function", "function": t} for t in tools]
            body["tool_choice"] = tool_choice

        payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        last_exc: Exception | None = None
        for attempt in range(1, 5):
            req = urllib.request.Request(
                url,
                data=payload_bytes,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self._request_timeout_sec) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("error") and not data.get("choices"):
                    raise RuntimeError(f"API error body: {str(data['error'])[:300]}")
                return data
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
                last_exc = RuntimeError(f"Chat HTTP {exc.code}: {err_body}")
                if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 4:
                    raise last_exc from exc
                time.sleep(min(2.0 * attempt, 10.0))
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt == 4:
                    raise
                time.sleep(min(2.0 * attempt, 10.0))
        raise last_exc or RuntimeError("Chat request failed")

    async def _ehr_get(self, environment: BaseEnvironment, path: str) -> dict[str, Any]:
        cmd = (
            "python3 -c "
            + shlex.quote(
                "import os, urllib.error, urllib.request; "
                "base=(os.environ.get('EHR_SERVER_URL') or os.environ.get('HAENV_EHR_URL') or 'http://ehr-server:8000').rstrip('/'); "
                "urls=[base]+(['http://127.0.0.1:8000'] if base=='http://ehr-server:8000' else []); "
                "err=None\n"
                "for u in urls:\n"
                " try:\n"
                f"  print(urllib.request.urlopen(u+{path!r}, timeout=60).read().decode('utf-8')); err=None; break\n"
                " except urllib.error.HTTPError: raise\n"
                " except urllib.error.URLError as e: err=e\n"
                "if err is not None: raise err"
            )
        )
        res = await environment.exec(cmd)
        if res.return_code != 0:
            raise RuntimeError(f"EHR GET {path} failed: {res.stderr or res.stdout}")
        return json.loads(res.stdout)

    async def _ehr_post_json(
        self, environment: BaseEnvironment, path: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        payload_b64 = base64.b64encode(
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        script = (
            "import base64, os, urllib.error, urllib.request; "
            f"data=base64.b64decode({payload_b64!r}); "
            "base=(os.environ.get('EHR_SERVER_URL') or os.environ.get('HAENV_EHR_URL') or 'http://ehr-server:8000').rstrip('/'); "
            "urls=[base]+(['http://127.0.0.1:8000'] if base=='http://ehr-server:8000' else []); "
            "err=None\n"
            "for u in urls:\n"
            f" req=urllib.request.Request(u+{path!r}, data=data, headers={{'Content-Type':'application/json'}}, method='POST')\n"
            " try:\n"
            "  print(urllib.request.urlopen(req, timeout=60).read().decode('utf-8')); err=None; break\n"
            " except urllib.error.HTTPError: raise\n"
            " except urllib.error.URLError as e: err=e\n"
            "if err is not None: raise err"
        )
        res = await environment.exec("python3 -c " + shlex.quote(script))
        if res.return_code != 0:
            return {"error": f"Tool transport failed: {res.stderr or res.stdout}"}
        return json.loads(res.stdout)

    async def _ehr_post_tool(
        self, environment: BaseEnvironment, name: str, arguments: Any
    ) -> dict[str, Any]:
        return await self._ehr_post_json(environment, "/tool", {"name": name, "arguments": arguments})

    async def _ehr_post_order_batch(
        self, environment: BaseEnvironment, targets: list[str]
    ) -> dict[str, Any]:
        return await self._ehr_post_json(environment, "/order-batch", {"targets": targets})

    async def _write_answer(self, environment: BaseEnvironment, answer_text: str) -> None:
        b64 = base64.b64encode(answer_text.encode("utf-8")).decode("ascii")
        script = (
            "import base64, pathlib; "
            f"pathlib.Path('/workspace/answer.json').write_bytes(base64.b64decode({b64!r}))"
        )
        res = await environment.exec("python3 -c " + shlex.quote(script))
        if res.return_code != 0:
            raise RuntimeError(f"Failed writing /workspace/answer.json: {res.stderr or res.stdout}")

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        url, api_key, model = self._resolve_endpoint()
        spec_doc = await self._ehr_get(environment, "/specs")
        max_rounds = min(self._max_rounds, int(spec_doc.get("max_rounds") or 32))
        max_calls = min(self._max_calls, int(spec_doc.get("max_calls") or 256))
        force_final = str(spec_doc.get("force_final") or "Return your final JSON answer now without tool calls.")

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": str(spec_doc["system"])},
            {"role": "user", "content": str(spec_doc["question"])},
        ]

        n_calls = 0
        final_answer = ""
        total_input_tokens = 0
        total_output_tokens = 0

        for round_idx in range(max_rounds + 1):
            latest_specs = await self._ehr_get(environment, "/specs")
            if latest_specs.get("budget_exhausted"):
                # Match upstream run_gated (if gk.spent >= budget: break): once a purchase round
                # exhausts 100% of the budget without an answer, the episode ends immediately.
                final_answer = ""
                break

            is_final = round_idx >= max_rounds or n_calls >= max_calls
            if is_final:
                messages.append({"role": "user", "content": force_final})
                tools: list[dict[str, Any]] = []
            else:
                tools = list(latest_specs.get("tools") or [])

            resp = await asyncio.to_thread(
                self._chat,
                url,
                api_key,
                model,
                messages,
                tools,
                "none" if is_final else "auto",
            )
            usage = resp.get("usage") or {}
            total_input_tokens += int(usage.get("prompt_tokens") or 0)
            total_output_tokens += int(usage.get("completion_tokens") or 0)

            choice = (resp.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            content = msg.get("content") or ""
            tool_calls = list(msg.get("tool_calls") or [])

            assistant_entry: dict[str, Any] = {"role": "assistant", "content": content}
            if tool_calls:
                assistant_entry["tool_calls"] = tool_calls
            messages.append(assistant_entry)

            if is_final:
                final_answer = json.dumps({"query_stop": "unanswered"}) if tool_calls else content
                break

            if not tool_calls:
                final_answer = content
                break

            # Mirror upstream solve_gated_round: enforce max_calls sequentially in turn order
            # and batch only valid order_test calls (exact {"target": str} dict when order_test
            # is offered) into a single purchase round; malformed/extra-arg calls go to /tool.
            offered_names = {str(t.get("name") or "") for t in tools}
            non_orders: list[tuple[str, str, Any, bool]] = []
            orders: list[tuple[str, str]] = []
            for idx, tc in enumerate(tool_calls):
                cid = str(tc.get("id") or f"call_{round_idx}_{idx}")
                fn = tc.get("function") or {}
                fname = str(fn.get("name") or "")
                raw_args = fn.get("arguments")
                if isinstance(raw_args, str):
                    try:
                        parsed_args: Any = json.loads(raw_args or "{}")
                    except ValueError:
                        parsed_args = raw_args
                elif raw_args is None:
                    parsed_args = {}
                else:
                    parsed_args = raw_args

                if (
                    fname == "order_test"
                    and "order_test" in offered_names
                    and n_calls < max_calls
                    and isinstance(parsed_args, dict)
                    and isinstance(parsed_args.get("target"), str)
                    and set(parsed_args) == {"target"}
                ):
                    n_calls += 1
                    orders.append((cid, parsed_args["target"]))
                elif n_calls >= max_calls:
                    non_orders.append((cid, fname, parsed_args, True))
                else:
                    n_calls += 1
                    non_orders.append((cid, fname, parsed_args, False))

            for cid, fname, parsed_args, over_limit in non_orders:
                if over_limit:
                    result = {"error": "Tool call budget exhausted"}
                else:
                    result = await self._ehr_post_tool(environment, fname, parsed_args)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": cid,
                        "name": fname,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

            if orders:
                if len(orders) == 1:
                    cid, target = orders[0]
                    res = await self._ehr_post_tool(environment, "order_test", {"target": target})
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": cid,
                            "name": "order_test",
                            "content": json.dumps(res, ensure_ascii=False),
                        }
                    )
                else:
                    batch = await self._ehr_post_order_batch(
                        environment,
                        [t for _, t in orders],
                    )
                    items = batch.get("results") or []
                    for i, (cid, _target) in enumerate(orders):
                        item_res = items[i] if i < len(items) else {"error": "Missing purchase result"}
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": cid,
                                "name": "order_test",
                                "content": json.dumps(item_res, ensure_ascii=False),
                            }
                        )

        await self._write_answer(environment, final_answer)

        context.n_input_tokens = total_input_tokens
        context.n_output_tokens = total_output_tokens
        (self.logs_dir / "transcript.json").write_text(
            json.dumps(messages, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
