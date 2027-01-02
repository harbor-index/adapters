"""Pure-stdlib EnvSimBench parsing, diffing, state-transition, and grading utilities.

Derived from upstream `cookieApril/EnvSimBench` (`Evaluation/10.eval_model.py` at
commit `efdb7ac4421b42a6b0ca1db69441138426adfbf5`), with two documented bug fixes
and strict input-validation hardening:
1. Proper verification of `delete`/`removed` keys via full post-state equality
   `pred_cfg == cfg_after` (upstream checked key presence even for deleted
   entries, causing 55/400 oracle deletions to fail).
2. Safe path resolution for dictionary keys containing literal dots (e.g.
   `terms.of.service` and `7203.T`, 2/400 samples), supporting both list-of-keys
   paths and greedy dotted-string path resolution against existing keys.
3. Strict validation of change types (allowlist only, rejecting non-string or
   unrecognized values), bounded list-index expansion (DoS protection),
   read-only traversal on deletes (no phantom intermediate dicts), required
   `config_changes` list, and string-typed `feedback`.
"""

from __future__ import annotations

import ast
import copy
import json
import re
from typing import Any

VALID_MUTATION_TYPES: frozenset[str] = frozenset({"add", "modify", "update", "set"})
VALID_DELETE_TYPES: frozenset[str] = frozenset({"delete", "remove", "removed"})
MAX_LIST_INDEX = 1024
MAX_LIST_GROWTH = 256

_PARSE_ERRORS = (
    json.JSONDecodeError,
    ValueError,
    SyntaxError,
    TypeError,
    RecursionError,
    MemoryError,
)


def _try_parse_json_or_literal(text: str) -> tuple[bool, Any]:
    """Parse JSON first, falling back to Python literal_eval without catching unrelated errors."""
    try:
        return True, json.loads(text)
    except _PARSE_ERRORS:
        pass
    try:
        return True, ast.literal_eval(text)
    except _PARSE_ERRORS:
        return False, None


def diff_dicts(
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    prefix_parts: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Compute leaf-level differences between two nested dicts."""
    changes: list[dict[str, Any]] = []
    before = before or {}
    after = after or {}
    prefix_parts = list(prefix_parts or [])

    keys: set[str] = set()
    if isinstance(before, dict):
        keys.update(before.keys())
    if isinstance(after, dict):
        keys.update(after.keys())

    for key in sorted(keys):
        parts = [*prefix_parts, key]
        path_str = ".".join(parts)
        b = before.get(key) if isinstance(before, dict) else None
        a = after.get(key) if isinstance(after, dict) else None
        if key not in before:
            changes.append(
                {
                    "path": path_str,
                    "path_parts": parts,
                    "type": "added",
                    "before": None,
                    "after": a,
                }
            )
        elif key not in after:
            changes.append(
                {
                    "path": path_str,
                    "path_parts": parts,
                    "type": "removed",
                    "before": b,
                    "after": None,
                }
            )
        elif isinstance(b, dict) and isinstance(a, dict):
            changes.extend(diff_dicts(b, a, prefix_parts=parts))
        elif b != a:
            changes.append(
                {
                    "path": path_str,
                    "path_parts": parts,
                    "type": "modified",
                    "before": b,
                    "after": a,
                }
            )
    return changes


def build_oracle_changes(
    cfg_before: dict[str, Any] | None,
    cfg_after: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Build canonical oracle config_changes from before/after states."""
    type_map = {"added": "add", "modified": "modify", "removed": "delete"}
    changes = diff_dicts(cfg_before, cfg_after)
    oracle_changes: list[dict[str, Any]] = []
    for ch in changes:
        parts = ch["path_parts"]
        path_val: str | list[str] = (
            parts if any("." in p for p in parts) else ch["path"]
        )
        entry: dict[str, Any] = {
            "type": type_map[ch["type"]],
            "path": path_val,
        }
        if ch["type"] != "removed":
            entry["value"] = ch["after"]
        oracle_changes.append(entry)
    return oracle_changes


def action_to_call(action: Any) -> str:
    """Format an action dict as `name(json_args)` matching upstream eval_model.py."""
    if not isinstance(action, dict):
        return str(action)
    name = action.get("name") or action.get("action") or "call"
    args = action.get("arguments") or action.get("args") or {}
    if isinstance(args, str):
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", args, re.IGNORECASE)
        if m:
            ok, parsed = _try_parse_json_or_literal(m.group(1).strip())
            if ok:
                args = parsed
    try:
        arg_str = json.dumps(args, ensure_ascii=False)
    except (TypeError, ValueError):
        arg_str = str(args)
    return f"{name}({arg_str})"


def extract_json(text: Any) -> Any:
    """Extract a JSON/Python-literal object from raw model output."""
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped:
        return None
    # Prefer direct full-string JSON first (avoid matching fenced code inside feedback).
    try:
        return json.loads(stripped)
    except _PARSE_ERRORS:
        pass
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped, re.IGNORECASE)
    if m:
        ok, obj = _try_parse_json_or_literal(m.group(1).strip())
        if ok:
            return obj
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        ok, obj = _try_parse_json_or_literal(stripped[start : end + 1])
        if ok:
            return obj
    m = re.search(r"\{[\s\S]*?\}", stripped)
    if m:
        ok, obj = _try_parse_json_or_literal(m.group(0))
        if ok:
            return obj
    return None


def parse_to_obj(value: Any) -> Any:
    """Normalize a full stringified JSON/literal feedback into a Python object.

    Requires the whole stripped string (or a single quoted inner string) to
    parse rather than extracting embedded `{...}` blocks from surrounding prose.
    """
    if isinstance(value, (dict, list)):
        return value
    if value is None or not isinstance(value, str):
        return value
    s = value.strip()
    if not s:
        return value
    ok, lit = _try_parse_json_or_literal(s)
    if ok:
        return lit
    if (s.startswith('"') and s.endswith('"')) or (
        s.startswith("'") and s.endswith("'")
    ):
        inner = s[1:-1].strip()
        ok, lit = _try_parse_json_or_literal(inner)
        if ok:
            return lit
    return value


def _split_path_against_dict(cur: Any, path_str: str) -> list[str]:
    """Resolve a dotted string path against nested dict keys (handling dotted keys)."""
    if not isinstance(cur, dict):
        return path_str.split(".")
    if path_str in cur:
        return [path_str]
    parts = path_str.split(".")
    resolved: list[str] = []
    node: Any = cur
    i = 0
    while i < len(parts):
        if isinstance(node, dict):
            matched = False
            for j in range(len(parts), i, -1):
                candidate = ".".join(parts[i:j])
                if candidate in node:
                    resolved.append(candidate)
                    node = node[candidate]
                    i = j
                    matched = True
                    break
            if matched:
                continue
        resolved.append(parts[i])
        node = None
        i += 1
    return resolved


def _parse_list_index(
    segment: str, current_len: int, *, allow_grow: bool
) -> int | None:
    """Parse a non-negative integer list index with strict bounds."""
    try:
        idx = int(segment)
    except ValueError:
        return None
    if idx < 0:
        return None
    if not allow_grow:
        return idx if idx < current_len else None
    if idx > MAX_LIST_INDEX or (idx - current_len) >= MAX_LIST_GROWTH:
        return None
    return idx


def apply_change(
    obj: Any,
    path: str | list[str] | Any,
    value: Any,
    change_type: Any,
) -> bool:
    """Apply a single validated add/modify/delete change to a nested config dict."""
    if not isinstance(change_type, str):
        return False
    ctype = change_type.strip().lower()
    is_delete = ctype in VALID_DELETE_TYPES
    if not is_delete and ctype not in VALID_MUTATION_TYPES:
        return False

    if isinstance(path, list):
        if not path or not all(isinstance(p, (str, int)) for p in path):
            return False
        parts = [str(p) for p in path]
    elif isinstance(path, str):
        if not path:
            return False
        parts = _split_path_against_dict(obj, path)
    else:
        return False

    cur = obj
    for p in parts[:-1]:
        if isinstance(cur, dict):
            if p not in cur:
                if is_delete:
                    return False
                cur[p] = {}
            cur = cur[p]
        elif isinstance(cur, list):
            idx = _parse_list_index(p, len(cur), allow_grow=not is_delete)
            if idx is None:
                return False
            while idx >= len(cur):
                cur.append({})
            cur = cur[idx]
        else:
            return False

    last = parts[-1]
    if is_delete:
        if isinstance(cur, dict):
            if last in cur:
                del cur[last]
                return True
            return False
        if isinstance(cur, list):
            idx = _parse_list_index(last, len(cur), allow_grow=False)
            if idx is None:
                return False
            cur.pop(idx)
            return True
        return False

    if isinstance(cur, dict):
        cur[last] = value
        return True
    if isinstance(cur, list):
        idx = _parse_list_index(last, len(cur), allow_grow=True)
        if idx is None:
            return False
        while idx >= len(cur):
            cur.append(None)
        cur[idx] = value
        return True
    return False


def get_arguments_count(step: dict[str, Any]) -> int:
    action = step.get("action")
    if not isinstance(action, dict):
        return 0
    args = action.get("arguments") or action.get("args") or {}
    if isinstance(args, dict):
        return len(args.keys())
    if isinstance(args, list):
        return len(args)
    try:
        parsed_args = json.loads(str(args))
    except _PARSE_ERRORS:
        return 0
    if isinstance(parsed_args, (dict, list)):
        return len(parsed_args)
    return 0


def get_success_from_observation(step: dict[str, Any]) -> bool | None:
    obs = step.get("observation")
    if obs is None:
        return None
    raw = obs.get("content") if isinstance(obs, dict) else obs
    if raw is None:
        return None
    parsed = parse_to_obj(raw)
    if isinstance(parsed, dict):
        val = parsed.get("success")
        if isinstance(val, bool):
            return val
    return None


def classify_step(step: dict[str, Any]) -> str:
    """Classify a benchmark step into one of EnvSimBench's 10 official strata."""
    success = get_success_from_observation(step)
    change_count = step.get("change_count")
    if success is False:
        return "first_success_false"
    if success is True and change_count == 0:
        arg_cnt = get_arguments_count(step)
        if arg_cnt == 0:
            return "first_change0_args0"
        if arg_cnt == 1:
            return "first_change0_args1"
        return "first_change0_other"
    if change_count is not None:
        try:
            cc = int(change_count)
        except (TypeError, ValueError):
            return "unknown"
        if cc == 1:
            return "second_simple_1"
        if cc == 2:
            return "second_simple_2"
        if cc == 3:
            return "second_medium_3"
        if cc == 4:
            return "second_medium_4"
        if cc == 5:
            return "second_medium_5"
        if cc == 6:
            return "second_medium_6"
        if 7 <= cc <= 12:
            return "second_difficult_7_12"
    return "unknown"


def difficulty_for_category(category: str) -> str:
    """Map EnvSimBench category to Harbor difficulty tier (easy/medium/hard)."""
    if category.startswith("first_") or category in (
        "second_simple_1",
        "second_simple_2",
    ):
        return "easy"
    if category.startswith("second_medium_"):
        return "medium"
    return "hard"


def grade_prediction(
    prediction_text: str,
    cfg_before: dict[str, Any],
    cfg_after: dict[str, Any],
    observation: Any,
) -> dict[str, Any]:
    """Deterministically grade a prediction JSON against ground truth."""
    parsed = extract_json(prediction_text)
    if not isinstance(parsed, dict):
        return {
            "parse_ok": False,
            "config_match": 0.0,
            "feedback_match": 0.0,
            "joint_match": 0.0,
            "reward": 0.0,
            "error": "failed_to_parse_json_object",
        }

    if "config_changes" not in parsed or not isinstance(parsed["config_changes"], list):
        return {
            "parse_ok": False,
            "config_match": 0.0,
            "feedback_match": 0.0,
            "joint_match": 0.0,
            "reward": 0.0,
            "error": "missing_or_invalid_config_changes",
        }

    changes_pred = parsed["config_changes"]
    pred_cfg = copy.deepcopy(cfg_before or {})
    all_applied = True
    for ch in changes_pred:
        if not isinstance(ch, dict):
            all_applied = False
            break
        ctype = ch.get("type")
        path = ch.get("path")
        if (
            isinstance(ctype, str)
            and ctype.strip().lower() in VALID_MUTATION_TYPES
            and "value" not in ch
            and "after" not in ch
        ):
            all_applied = False
            break
        val = ch.get("value") if "value" in ch else ch.get("after")
        if not apply_change(pred_cfg, path, val, ctype):
            all_applied = False
            break

    config_ok = all_applied and (pred_cfg == (cfg_after or {}))

    feedback_pred_raw = parsed.get("feedback")
    feedback_true_raw = (
        observation.get("content") if isinstance(observation, dict) else observation
    )
    if not isinstance(feedback_pred_raw, str):
        feedback_ok = False
    else:
        feedback_pred = parse_to_obj(feedback_pred_raw)
        feedback_true = parse_to_obj(feedback_true_raw)
        feedback_ok = feedback_pred == feedback_true

    config_match = 1.0 if config_ok else 0.0
    feedback_match = 1.0 if feedback_ok else 0.0
    joint_match = 1.0 if (config_ok and feedback_ok) else 0.0

    return {
        "parse_ok": True,
        "config_match": config_match,
        "feedback_match": feedback_match,
        "joint_match": joint_match,
        "reward": joint_match,
    }


def grade_prediction_upstream_unmodified(
    prediction_text: str,
    cfg_before: dict[str, Any],
    cfg_after: dict[str, Any],
    observation: Any,
) -> dict[str, float]:
    """Reproduce unmodified upstream Evaluation/10.eval_model.py scoring for comparison."""
    parsed = extract_json(prediction_text)
    if not isinstance(parsed, dict):
        return {"config_match": 0.0, "feedback_match": 0.0, "joint_match": 0.0}

    pred_cfg = copy.deepcopy(cfg_before or {})
    changes_pred = parsed.get("config_changes", [])
    if isinstance(changes_pred, list):
        for ch in changes_pred:
            if not isinstance(ch, dict):
                continue
            path = ch.get("path")
            if not path:
                continue
            if isinstance(path, list):
                if not all(isinstance(p, (str, int)) for p in path):
                    continue
                parts = [str(p) for p in path]
            else:
                parts = str(path).split(".")
            cur: Any = pred_cfg
            ok = True
            for p in parts[:-1]:
                if isinstance(cur, dict):
                    if p not in cur:
                        cur[p] = {}
                    cur = cur[p]
                elif isinstance(cur, list):
                    idx = _parse_list_index(str(p), len(cur), allow_grow=True)
                    if idx is None:
                        ok = False
                        break
                    while idx >= len(cur):
                        cur.append({})
                    cur = cur[idx]
                else:
                    ok = False
                    break
            if not ok:
                continue
            last = parts[-1]
            ctype = ch.get("type")
            val = ch.get("value") if "value" in ch else ch.get("after")
            if ctype in ("delete", "removed"):
                if isinstance(cur, dict) and last in cur:
                    del cur[last]
                elif isinstance(cur, list):
                    idx = _parse_list_index(str(last), len(cur), allow_grow=False)
                    if idx is not None:
                        cur.pop(idx)
            elif isinstance(cur, dict):
                cur[last] = val
            elif isinstance(cur, list):
                idx = _parse_list_index(str(last), len(cur), allow_grow=True)
                if idx is not None:
                    while idx >= len(cur):
                        cur.append(None)
                    cur[idx] = val

    actual_changes = diff_dicts(cfg_before, cfg_after)
    all_matched = True
    for a in actual_changes:
        parts = a["path"].split(".")
        cur = pred_cfg
        for k in parts:
            if isinstance(cur, dict) and k in cur:
                cur = cur[k]
            else:
                cur = None
                all_matched = False
                break
        if not all_matched or cur != a["after"]:
            all_matched = False
            break

    fb_true_raw = (
        observation.get("content") if isinstance(observation, dict) else observation
    )
    fb_ok = parse_to_obj(parsed.get("feedback")) == parse_to_obj(fb_true_raw)
    cm = 1.0 if all_matched else 0.0
    fm = 1.0 if fb_ok else 0.0
    jm = 1.0 if (all_matched and fb_ok) else 0.0
    return {"config_match": cm, "feedback_match": fm, "joint_match": jm}
