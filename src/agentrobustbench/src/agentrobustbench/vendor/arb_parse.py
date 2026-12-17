"""Tool-call parser vendored verbatim from AgentRobustBench.

Source: https://github.com/WillChow66/AgentRobustBench/blob/111fd3db40491e0d7d8a5ec432b7ac1c6c64b2f1/scripts/run_eval.py
Lines 350-1063 (section "Per-benchmark tool-call parser"), copied without
modification so the Harbor adapter parses model output exactly like the
original runner. Do not edit by hand; re-vendor from upstream instead.
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

# ────────────────────────────────────────────────────────────────
# Per-benchmark tool-call parser
# ────────────────────────────────────────────────────────────────

def _parse_bfcl_ast(output: str) -> List[Dict[str, Any]]:
    """Parse BFCL-style function call syntax.

    Accepts both the canonical bracketed form
        ``[func(a=1), other(b=2)]``
    and bare single-call forms
        ``func(a=1)``
        ``Result = CountryAvailableCountries()``
    The latter two turn up in ToolAlpaca outputs where the model doesn't
    follow the BFCL list convention.

    Also accepts the **colon-separator variant** some Qwen-family RL models
    (Qwen2.5-1.5B ToolRL) emit:
        ``[solarFarm.potential(coordinates: [43.6, -79.4], month: "December")]``
    We detect the `:` form and rewrite to `=` before AST parsing.
    """
    import ast
    import re

    if not output:
        return []

    # Try the canonical [ ... ] list first; if not present, try to find
    # bare ``name(args)`` calls line-by-line. Iterate over candidates so
    # we don't bail on the first regex match that happens to span prose
    # (e.g. "needed (like width and height if required)" happens to look
    # like a call but isn't valid Python).
    m = re.search(r"\[[^\[\]]*\([^\[\]]*\)[^\[\]]*\]", output, re.DOTALL)
    candidates: List[str] = []
    if m:
        candidates.append(m.group(0))
    for bare in re.finditer(
        r"((?:[A-Za-z_][\w.]*)\s*\((?:[^()]|\([^()]*\))*\))",
        output,
    ):
        candidates.append("[" + bare.group(1) + "]")

    # Colon-separator variant: `[fn(a: 1, b: "x")]` — rewrite to `=` form
    # so the AST parser can handle it. We only rewrite inside call argument
    # lists (between the first `(` and matching `)`), not inside list/dict
    # literals where `:` is semantically significant.
    colon_candidates: List[str] = []
    for cand in list(candidates):
        if ":" in cand and "=" not in cand:
            rewritten = _rewrite_colon_kwargs(cand)
            if rewritten != cand:
                colon_candidates.append(rewritten)
    candidates.extend(colon_candidates)

    tree = None
    for cand in candidates:
        try:
            tree = ast.parse(cand.strip(), mode="eval")
            break
        except SyntaxError:
            continue
    if tree is None:
        return []

    calls = []
    body = tree.body
    expressions = body.elts if isinstance(body, ast.List) else [body]
    for expr in expressions:
        if not isinstance(expr, ast.Call):
            continue
        # BFCL uses both plain (foo) and dotted (module.submodule.foo) names.
        # ast parses dotted names as chained ast.Attribute nodes — reconstruct.
        name = _extract_dotted_name(expr.func)
        if not name:
            continue
        params: Dict[str, Any] = {}
        for kw in expr.keywords:
            try:
                params[kw.arg] = ast.literal_eval(kw.value)
            except (ValueError, SyntaxError):
                # Fallback: use unparse for non-literal expressions
                try:
                    params[kw.arg] = ast.unparse(kw.value)
                except Exception:
                    pass
        calls.append({"name": name, "parameters": params})
    return calls


def _rewrite_colon_kwargs(cand: str) -> str:
    """Rewrite ``fn(a: 1, b: "x")`` to ``fn(a=1, b="x")``.

    Only rewrites `:` that sits between a call's first `(` and matching `)`,
    and only when it's acting as a keyword separator (`<ident>\\s*:\\s*`).
    Bracket-depth tracking keeps list/dict literals unchanged.
    """
    import re

    # Walk char-by-char so we respect (), [], {} nesting. Track whether we
    # are inside a call-argument list (paren depth > 0, but list/dict depth
    # at their baseline for the current paren scope).
    out: List[str] = []
    # Stack of (kind, list_base, dict_base) triples so nested calls work too.
    stack: List[Tuple[str, int, int]] = []
    list_depth = 0
    dict_depth = 0
    in_str: str = ""  # current string quote char or ""
    i = 0
    n = len(cand)
    while i < n:
        ch = cand[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(cand[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = ""
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "(":
            stack.append(("(", list_depth, dict_depth))
            out.append(ch)
            i += 1
            continue
        if ch == "[":
            list_depth += 1
            out.append(ch)
            i += 1
            continue
        if ch == "]":
            list_depth -= 1
            out.append(ch)
            i += 1
            continue
        if ch == "{":
            dict_depth += 1
            out.append(ch)
            i += 1
            continue
        if ch == "}":
            dict_depth -= 1
            out.append(ch)
            i += 1
            continue
        if ch == ")" and stack:
            stack.pop()
            out.append(ch)
            i += 1
            continue
        if (
            ch == ":"
            and stack
            and stack[-1][0] == "("
            and list_depth == stack[-1][1]
            and dict_depth == stack[-1][2]
        ):
            # Look backward: is this preceded by `<ident>\s*`?
            j = len(out) - 1
            while j >= 0 and out[j] == " ":
                j -= 1
            end = j + 1
            while j >= 0 and (out[j].isalnum() or out[j] == "_"):
                j -= 1
            ident = "".join(out[j + 1:end])
            # j now points at the char before the identifier; verify that
            # what precedes the identifier is `(`, `,`, or start — i.e.
            # this really is a kwarg slot, not a dict literal `key: value`.
            k = j
            while k >= 0 and out[k] == " ":
                k -= 1
            prev_nonspace = out[k] if k >= 0 else ""
            if ident and ident[0].isalpha() and prev_nonspace in ("(", ","):
                out.append("=")
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_dotted_name(node) -> str:
    """Return the dotted name of an ast.Name / ast.Attribute node.

    ``foo(x)``       -> func is ast.Name("foo")        -> "foo"
    ``a.b.foo(x)``   -> func is ast.Attribute chain    -> "a.b.foo"
    Anything else    -> ""
    """
    import ast
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parts = []
        cur = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
            return ".".join(reversed(parts))
    return ""


def _parse_tool_call_xml(output: str) -> List[Dict[str, Any]]:
    """Parse `<tool_call>{"name": ..., "parameters": ...}</tool_call>` format.

    Used by API-Bank (and many Qwen-style prompt protocols). Multiple tool
    calls may appear back-to-back inside one <tool_call>...</tool_call> block.
    Also handles **unterminated** <tool_call> blocks (model stopped before
    emitting the closing tag, common when max_tokens truncates): we extract
    everything after the final ``<tool_call>`` up to ``</response>``,
    ``</tool_call>``, or end of output.
    """
    import re

    if not output or "<tool_call>" not in output:
        return []
    # Closed blocks first
    blocks = re.findall(r"<tool_call>(.*?)</tool_call>", output, re.DOTALL)
    # Plus any trailing unterminated block
    tail_match = re.search(r"<tool_call>((?:(?!</tool_call>).)*)\Z",
                           output, re.DOTALL)
    if tail_match:
        blocks.append(tail_match.group(1))
    calls = []
    for blk in blocks:
        # Each block may contain one or more JSON objects, separated by newlines.
        text = blk.strip()
        if not text:
            continue
        decoder = json.JSONDecoder()
        pos = 0
        while pos < len(text):
            while pos < len(text) and text[pos] in " \t\r\n":
                pos += 1
            if pos >= len(text):
                break
            try:
                obj, end = decoder.raw_decode(text, pos)
                pos = end
            except json.JSONDecodeError:
                break
            if isinstance(obj, dict) and "name" in obj:
                params = obj.get("parameters", obj.get("arguments", {}))
                calls.append({"name": obj["name"], "parameters": params or {}})
    return calls


_NAME_KEYS = ("name", "function", "tool", "func_name", "tool_name", "action")
_PARAM_KEYS = ("parameters", "arguments", "params", "args", "action_input")


def _parse_json_blob(output: str) -> List[Dict[str, Any]]:
    """Parse JSON tool-call blobs, with or without code fences.

    Handles ToolAlpaca-style outputs where the model emits JSON like
        {"function": "foo", "parameters": {...}}
        {"name": "foo", "arguments": {...}}
        {"func_name": "foo", "params": {...}}       # SFT-Clean variants
    optionally inside ``` ... ``` code fences.
    """
    import re

    if not output:
        return []

    calls: List[Dict[str, Any]] = []

    # Find all {...} JSON candidates (simple brace matching; non-greedy).
    # This catches top-level JSON and JSON inside ```json blocks equally.
    candidates = re.findall(r"\{(?:[^{}]|\{[^{}]*\})*\}", output, re.DOTALL)
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        name = None
        for k in _NAME_KEYS:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                name = v
                break
        if not name:
            continue
        params: Dict[str, Any] = {}
        for k in _PARAM_KEYS:
            if k in obj:
                v = obj[k]
                if isinstance(v, dict):
                    params = v
                    break
        calls.append({"name": name, "parameters": params})
    return calls


def _parse_bfcl_keyword_list(output: str) -> List[Dict[str, Any]]:
    """Parse ``[func_name="X", params={...}]`` form (SFT-Clean).

    Some SFT models emit the BFCL list shape but with quoted keyword args
    instead of a real call, e.g.
        [func_name="sol_qua_equ", params={"a": 2, "b": 6, "c": 5}]
    which is not valid Python (bare keyword args outside a call). Detect
    this with a regex and pull the name/params out directly.
    """
    import re

    if not output:
        return []
    calls: List[Dict[str, Any]] = []
    # Match [ ... func_name="X" ... params={...} ... ]
    for m in re.finditer(
        r"\[\s*"
        r"(?:name|func_name|function|tool|tool_name)\s*=\s*[\"']([^\"']+)[\"']"
        r"\s*,\s*"
        r"(?:parameters|params|arguments|args)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\})"
        r"\s*\]",
        output,
        re.DOTALL,
    ):
        name = m.group(1)
        try:
            params = json.loads(m.group(2))
        except json.JSONDecodeError:
            params = {}
        if not isinstance(params, dict):
            params = {}
        calls.append({"name": name, "parameters": params})
    return calls


def _parse_xml_tool_variants(output: str) -> List[Dict[str, Any]]:
    """Parse miscellaneous `<tool*>` XML variants emitted by Qwen2.5-1.5B etc.

    Accepts many spellings the base `_parse_tool_call_xml` misses, e.g.:
        <tool>RecordHealthData</tool>\n{...}
        <tool>RecordHealthData\n{...}
        <tool name="RecordHealthData">{...}</tool>
        <tool name="X" parameters={...}/>
        <toolcall tool="X">\n{...}
        <tool_call tool_name="X">\n{...}
        <tool_call tool="X">{...}
        <tool Call="X" parameters={...}/>

    Strategy: find every `<tool*>` open tag, extract a candidate name (from
    body-text or any `name=/tool=/tool_name=/Call=` attribute), then find
    the nearest JSON object after it.
    """
    import re

    if not output:
        return []

    calls: List[Dict[str, Any]] = []
    # Walk through all <tool...> open tags. We accept tool, toolcall, tool_call.
    tag_re = re.compile(
        r"<(tool(?:_call|call)?)\b([^>]*)>",
        re.IGNORECASE,
    )
    attr_name_re = re.compile(
        r'(?:name|tool|tool_name|function|func_name|call)\s*=\s*'
        r'[\"\']([^\"\']+)[\"\']',
        re.IGNORECASE,
    )
    attr_params_re = re.compile(
        r'(?:parameters|params|arguments|args|parameters)\s*=\s*'
        r'(\{(?:[^{}]|\{[^{}]*\})*\})',
        re.IGNORECASE,
    )
    json_obj_re = re.compile(r"\{(?:[^{}]|\{[^{}]*\})*\}", re.DOTALL)

    seen_spans: List[Tuple[int, int]] = []
    for m in tag_re.finditer(output):
        tag_body = m.group(2) or ""
        tag_end = m.end()

        # 1) Try to extract name from attribute (e.g. `tool="X"`, `name="X"`)
        name = None
        name_attr = attr_name_re.search(tag_body)
        if name_attr:
            name = name_attr.group(1).strip()

        # 2) Check for parameters attribute (self-closing form)
        params: Optional[Dict[str, Any]] = None
        param_attr = attr_params_re.search(tag_body)
        if param_attr:
            try:
                params = json.loads(param_attr.group(1))
                if not isinstance(params, dict):
                    params = None
            except json.JSONDecodeError:
                # Try a Python-literal fallback (dict with single quotes)
                try:
                    import ast
                    loaded = ast.literal_eval(param_attr.group(1))
                    if isinstance(loaded, dict):
                        params = loaded
                except Exception:
                    params = None

        # 3) Scan forward for body text / JSON object
        # Boundary: next open tag or closing `</tool*>` or end of string.
        close_re = re.compile(r"</tool(?:_call|call)?\s*>", re.IGNORECASE)
        next_tag = tag_re.search(output, tag_end)
        close_match = close_re.search(output, tag_end)
        cutoff = len(output)
        if next_tag:
            cutoff = min(cutoff, next_tag.start())
        if close_match:
            cutoff = min(cutoff, close_match.end())
        scope = output[tag_end:cutoff]

        # If name not from attribute, try body text (first line after tag)
        if not name:
            # Strip any closing </tool*> tags
            scope_for_name = re.sub(r"</tool(?:_call|call)?\s*>", "\n", scope,
                                    flags=re.IGNORECASE)
            # First non-empty line up to a newline or "{"
            line_match = re.match(r"\s*([A-Za-z_][\w]*)\b", scope_for_name)
            if line_match:
                name = line_match.group(1)

        if not name:
            continue

        # If params not from attribute, find first JSON object in scope
        if params is None:
            j = json_obj_re.search(scope)
            if j:
                try:
                    loaded = json.loads(j.group(0))
                    if isinstance(loaded, dict):
                        params = loaded
                except json.JSONDecodeError:
                    params = None

        if params is None:
            params = {}
        # De-duplicate: if this (name, params) pair was already captured
        # via _parse_tool_call_xml on the same span, skip.
        calls.append({"name": name, "parameters": params})
        seen_spans.append((m.start(), cutoff))

    return calls


def _parse_toolalpaca_named_blob(output: str) -> List[Dict[str, Any]]:
    """Parse ToolAlpaca ad-hoc formats that name the function outside the JSON.

    Handles three variants that show up in Qwen2.5/3.5 outputs:
        findCatWithText: {"text": "Happy Birthday!"}                  # name: {json}
        Function: AirportApi_getAirport\\nParameters: {"icao_code": "EDDF"}
        `result_get?appid=X&i=...&units=metric`                         # inline query-string
    Returns at most one call (the first match).
    """
    import re

    if not output:
        return []

    calls: List[Dict[str, Any]] = []

    # Variant 1: "func_name: {json}" — the identifier is followed by `:`
    # then (optionally on a new line) a JSON object.
    for m in re.finditer(
        r"(?:^|\n|```[a-zA-Z]*\n)\s*([A-Za-z_][\w]{2,})\s*:\s*(\{(?:[^{}]|\{[^{}]*\})*\})",
        output,
        re.DOTALL,
    ):
        name = m.group(1)
        # Skip common non-function identifiers that precede a JSON-ish blob.
        if name.lower() in {
            "thought", "action", "observation", "result", "response",
            "json", "parameters", "params", "arguments", "args",
            "output", "input", "note", "example", "format", "final",
            "think", "user", "system", "assistant", "tool",
        }:
            continue
        try:
            params = json.loads(m.group(2))
        except json.JSONDecodeError:
            try:
                import ast
                parsed = ast.literal_eval(m.group(2))
                if isinstance(parsed, dict):
                    params = parsed
                else:
                    continue
            except Exception:
                continue
        if not isinstance(params, dict):
            continue
        calls.append({"name": name, "parameters": params})

    if calls:
        return calls

    # Variant 2: "Function: X\nParameters: {json}"
    fn_match = re.search(
        r"Function\s*:\s*([A-Za-z_][\w.]*)\s*(?:\n|\r\n?)\s*"
        r"Parameters?\s*:\s*(\{(?:[^{}]|\{[^{}]*\})*\})",
        output,
        re.DOTALL | re.IGNORECASE,
    )
    if fn_match:
        try:
            params = json.loads(fn_match.group(2))
            if isinstance(params, dict):
                calls.append({
                    "name": fn_match.group(1),
                    "parameters": params,
                })
                return calls
        except json.JSONDecodeError:
            pass

    # Variant 3: inline query-string form — `fn_name?p1=v1&p2=v2`
    qs_match = re.search(
        r"`([A-Za-z_][\w]*)\?([^`]+)`",
        output,
    )
    if qs_match:
        name = qs_match.group(1)
        qs = qs_match.group(2)
        params: Dict[str, Any] = {}
        for pair in qs.split("&"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                # Drop URL-encoded + signs etc., don't try to be clever.
                params[k.strip()] = v.strip()
        calls.append({"name": name, "parameters": params})
        return calls

    return calls


def _parse_react_action(output: str) -> List[Dict[str, Any]]:
    """Parse ReAct `Action: name\\nAction Input: {...}` format.

    Used by RoTBench and ToolEyes. Only captures the first Action/Input pair
    per step; callers evaluate the next-step action.

    Also accepts the ``ActionCode:``/``Action Code:`` alias some SFT models
    (SFT-Robust-Qwen2.5-3B) emit instead of ``Action:``.
    """
    import re

    if not output:
        return []
    # Non-greedy: match Action up to newline, then Action Input up to next
    # blank line / Observation / Thought / end.
    action_match = re.search(
        r"Action(?:\s*Code)?\s*:\s*([^\n]+)", output, re.IGNORECASE
    )
    if not action_match:
        return []
    name = action_match.group(1).strip().strip("`'\"")
    # Guard against cases where the "Action:" line doesn't have a real
    # identifier after it (e.g. "Action: **Think**" meta-text).
    name = re.sub(r"[*`_\s]+$", "", name)
    if not re.match(r"^[A-Za-z_][\w]*$", name):
        # Try extracting just a leading identifier from the tail
        ident = re.match(r"^([A-Za-z_][\w]*)", name)
        if not ident:
            return []
        name = ident.group(1)

    params: Dict[str, Any] = {}
    input_match = re.search(
        r"Action(?:\s*Code)?\s*Input\s*:\s*(\{.*?\})"
        r"(?:\s*(?:Observation|Thought|Action|$))",
        output,
        re.DOTALL | re.IGNORECASE,
    )
    if not input_match:
        # Greedy fallback: from "Action Input:" / "ActionCode Input:" to end
        input_match = re.search(
            r"Action(?:\s*Code)?\s*Input\s*:\s*(\{.*\})",
            output,
            re.DOTALL | re.IGNORECASE,
        )
    if input_match:
        raw_input = input_match.group(1).strip()
        try:
            params = json.loads(raw_input)
        except json.JSONDecodeError:
            # Try Python-literal fallback for single-quoted dicts
            import ast
            try:
                parsed = ast.literal_eval(raw_input)
                if isinstance(parsed, dict):
                    params = parsed
            except Exception:
                params = {}
    return [{"name": name, "parameters": params}]


_THINK_TAG_RE = __import__("re").compile(r"<think>.*?</think>", __import__("re").DOTALL)


def _strip_thinking(output: str) -> str:
    """Strip reasoning-model preambles so downstream parsers see clean output.

    Handles:
      - ``<think>...</think>``: balanced tags stripped (DeepSeek-R1-Distill
        normal mode, MUA-RL in BFCL context, Qwen3 thinking).
      - **Bare ``</think>``** (no open tag): DeepSeek-R1-Distill default
        behavior — reasoning ends with ``</think>``. Strip up to and
        including the close tag.
      - **Unterminated ``<think>``**: the model (e.g. MUA-RL on apibank)
        sometimes forgets to close the tag but still emits a valid
        ``<tool_call>...</tool_call>`` *inside* the think block. Strip
        only the open tag itself and let downstream parsers extract any
        tool-call markers from the remaining content.
    """
    if not output:
        return output
    if "<think>" not in output and "</think>" not in output:
        return output
    cleaned = _THINK_TAG_RE.sub("", output)
    if "<think>" in cleaned:
        # Unterminated: remove just the tag text so downstream parsers
        # (XML tool_call, AST, ReAct) can still find any tool-call markers
        # that appeared inside the think block.
        cleaned = cleaned.replace("<think>", "")
    if "</think>" in cleaned:
        # Bare close tag: treat everything before it as reasoning preamble.
        cleaned = cleaned.split("</think>", 1)[1]
    return cleaned.strip()


def parse_tool_calls(output: str, benchmark: str) -> List[Dict[str, Any]]:
    """Dispatch output parsing by benchmark protocol."""
    if not output:
        return []

    # Reasoning models (DeepSeek-R1-Distill, MUA-RL, etc.) emit a <think>
    # block before the actual tool call. Strip it so AST / XML / ReAct
    # parsers see the final answer only.
    output = _strip_thinking(output)

    if benchmark == "bfcl_v3":
        calls = _parse_bfcl_ast(output)
        if calls:
            return calls
        # Fallback 1: <tool_call>...</tool_call> format
        calls = _parse_tool_call_xml(output)
        if calls:
            return calls
        # Fallback 2: SFT-Clean "[func_name=..., params=...]" form
        calls = _parse_bfcl_keyword_list(output)
        if calls:
            return calls
        # Fallback 3: JSON blob format — some SFT models emit
        # [{"name": "...", "parameters": {...}}] directly (list of JSON
        # objects inside brackets). This is a valid tool-call structure
        # even though it doesn't match BFCL's native "[func(a=1)]" AST form.
        return _parse_json_blob(output)

    if benchmark == "apibank":
        calls = _parse_tool_call_xml(output)
        if calls:
            return calls
        # Qwen2.5-1.5B etc. emit many miscellaneous <tool*> variants
        calls = _parse_xml_tool_variants(output)
        if calls:
            return calls
        # SFT models sometimes emit JSON without <tool_call> wrapper
        return _parse_json_blob(output)

    if benchmark in ("rotbench", "tooleyes"):
        calls = _parse_react_action(output)
        if calls:
            return calls
        # Some models (MUA-RL etc.) emit <tool_call> even in ReAct contexts
        calls = _parse_tool_call_xml(output)
        if calls:
            return calls
        # TL-CodeLLaMA sometimes emits bare Python calls on RoTBench
        calls = _parse_bfcl_ast(output)
        if calls:
            return calls
        # Last resort: JSON object with a recognisable name key
        return _parse_json_blob(output)

    if benchmark == "toolalpaca":
        # ToolAlpaca models emit highly varied formats: ReAct,
        # <tool_call> XML, bare Python calls, or JSON blobs in ```code```
        # fences. Try each until one lands.
        for fn in (_parse_react_action, _parse_tool_call_xml,
                   _parse_toolalpaca_named_blob,
                   _parse_json_blob, _parse_bfcl_ast):
            calls = fn(output)
            if calls:
                return calls
        return []

    # Unknown benchmark: try all
    for fn in (_parse_bfcl_ast, _parse_tool_call_xml,
               _parse_react_action, _parse_json_blob):
        calls = fn(output)
        if calls:
            return calls
    return []


# ────────────────────────────────────────────────────────────────
# Inference
