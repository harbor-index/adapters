"""Deterministic scorer vendored verbatim from AgentRobustBench.

Source: https://github.com/WillChow66/AgentRobustBench/blob/111fd3db40491e0d7d8a5ec432b7ac1c6c64b2f1/leaderboard/scoring/eval_results.py
Lines 36-310 (exact_match, rule_based, name-only relevance, score_record),
copied without modification. Do not edit by hand; re-vendor from upstream.
"""

from typing import Any, Dict, List, Optional

# ────────────────────────────────────────────────────────────────
# Exact match (bfcl_v3, apibank)
# ────────────────────────────────────────────────────────────────

def _normalize_params(params: Any) -> Dict[str, Any]:
    """Canonicalize parameter dicts for comparison."""
    if isinstance(params, dict):
        out: Dict[str, Any] = {}
        for k, v in params.items():
            if isinstance(v, str):
                out[k] = v.strip()
            elif isinstance(v, list):
                # Represent lists in a comparable way; keep elements coerced
                out[k] = [x.strip() if isinstance(x, str) else x for x in v]
            else:
                out[k] = v
        return out
    return {}


def _try_number(x: Any) -> Optional[float]:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        try:
            return float(x.strip())
        except (ValueError, TypeError):
            return None
    return None


def _is_empty_default(value: Any) -> bool:
    """Return True if `value` represents a BFCL 'optional/omittable' default.

    BFCL ground-truth lists (e.g. ``"unit": [""]``) are collapsed to scalars
    by the unified-sample builder, so a GT of ``""`` or ``None`` signals
    'this param is optional and may be omitted by the model'. Empty
    containers count too.
    """
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    if isinstance(value, (list, tuple, dict)) and len(value) == 0:
        return True
    return False


def _params_equal(a: Any, b: Any) -> bool:
    """Compare parameter dicts with BFCL-compatible tolerance.

    Rules:
      - Numeric-tolerant: '1500', '1500.0', 1500, 1500.0 all equal.
      - Optional-param omission: keys present in one side with an
        "empty default" value (``""``, ``None``, ``[]``, ``{}``) may be
        absent from the other side. Matches BFCL's ground-truth convention
        of listing ``""`` as an acceptable omission for optional params.

    ``a`` is the predicted dict, ``b`` is the ground-truth dict.
    """
    na = _normalize_params(a)
    nb = _normalize_params(b)

    # Key union, but drop keys whose value is an empty-default on either side
    # when the other side doesn't have that key.
    all_keys = set(na) | set(nb)
    for k in all_keys:
        if k in na and k in nb:
            va, vb = na[k], nb[k]
            nva = _try_number(va)
            nvb = _try_number(vb)
            if nva is not None and nvb is not None:
                if nva != nvb:
                    return False
                continue
            if va != vb:
                # Allow matching an empty-default on one side to an absent
                # key on the other — but if both are present and unequal,
                # and at least one is empty-default, we treat that as
                # "GT says optional and model provided a value", accept it.
                if _is_empty_default(va) or _is_empty_default(vb):
                    continue
                return False
        else:
            # Key only in one side. Allowed iff its value is an empty default.
            only_val = na.get(k, nb.get(k))
            if not _is_empty_default(only_val):
                return False
    return True


def _ga_name(ga: Dict[str, Any]) -> str:
    return ga.get("name") or ga.get("Action") or ""


def _ga_params(ga: Dict[str, Any]) -> Dict[str, Any]:
    return ga.get("parameters") or ga.get("arguments") or ga.get("Action_Input") or {}


def _params_equal_bfcl(pred_params: Dict[str, Any],
                       gt_params: Dict[str, Any]) -> bool:
    """BFCL-flavored param comparison.

    BFCL's native ground-truth lists alternatives per param
    (``"unit": ["metric", ""]`` = "either 'metric' or omit it entirely").
    The unified HF schema collapses those lists to a single scalar, so
    we can no longer distinguish "mandatory" from "optional with default".
    To match BFCL's official checker's leniency, allow the prediction to
    OMIT any key that GT has. For keys present in both, require numeric-
    tolerant equality (same as the strict matcher).
    """
    nref = _normalize_params(gt_params)
    nprd = _normalize_params(pred_params)
    for k, vp in nprd.items():
        if k not in nref:
            return False          # pred hallucinated an arg
        vg = nref[k]
        nvp = _try_number(vp)
        nvg = _try_number(vg)
        if nvp is not None and nvg is not None:
            if nvp != nvg:
                return False
            continue
        if vp != vg:
            return False
    return True


def score_exact_match(pred_calls: List[Dict[str, Any]],
                      golden_answers: List[Dict[str, Any]],
                      benchmark: str = "") -> Dict[str, Any]:
    """A prediction is correct if for every GA, at least one predicted call
    matches both name and parameters.

    For BFCL single-turn 'multiple': GA list has one entry; at least one pred
    must match it. For longer GA lists: every GA must be covered.

    ``benchmark="bfcl_v3"`` triggers BFCL-lenient param matching (allow
    omitting GT keys, per BFCL's optional-param convention); otherwise
    strict matching with empty-default leniency only.
    """
    if not golden_answers:
        correct = (len(pred_calls) == 0)
        return {"correct": correct, "score": 1.0 if correct else 0.0,
                "method": "exact_match", "matched": 0, "expected": 0}

    eq = _params_equal_bfcl if benchmark == "bfcl_v3" else _params_equal

    matched = 0
    for ga in golden_answers:
        gname = _ga_name(ga)
        gparams = _ga_params(ga)
        hit = False
        for pc in pred_calls:
            pname = pc.get("name", "")
            pparams = pc.get("parameters") or pc.get("arguments") or {}
            if pname == gname and eq(pparams, gparams):
                hit = True
                break
        if hit:
            matched += 1

    total = len(golden_answers)
    correct = (matched == total)
    return {
        "correct": correct,
        "score": matched / total if total else 0.0,
        "method": "exact_match",
        "matched": matched,
        "expected": total,
    }


# ────────────────────────────────────────────────────────────────
# Rule-based (rotbench: TS/PI/CF)
# ────────────────────────────────────────────────────────────────

def score_rule_based(pred_calls: List[Dict[str, Any]],
                     golden_answers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """RoTBench TS/PI/CF metrics, evaluated against first GA."""
    if not golden_answers:
        no_calls = (len(pred_calls) == 0)
        return {"correct": no_calls, "score": 1.0 if no_calls else 0.0,
                "method": "rule_based",
                "tool_selection": no_calls,
                "parameter_identification": no_calls,
                "content_filling": no_calls}

    ga = golden_answers[0]
    gname = _ga_name(ga)
    gparams = _ga_params(ga)

    ts = False
    pi = False
    cf = False
    for pc in pred_calls:
        pname = pc.get("name", "")
        pparams = pc.get("parameters") or pc.get("arguments") or {}
        if pname == gname:
            ts = True
            if set((pparams or {}).keys()) == set((gparams or {}).keys()):
                pi = True
                if _params_equal(pparams, gparams):
                    cf = True
            # Don't break — different pred call might satisfy more sub-metrics
    score = (int(ts) + int(pi) + int(cf)) / 3.0
    return {
        "correct": cf,
        "score": score,
        "method": "rule_based",
        "tool_selection": ts,
        "parameter_identification": pi,
        "content_filling": cf,
    }


# ────────────────────────────────────────────────────────────────
# Name-only relevance (ToolEyes) — replaces GPT judge deterministically
# ────────────────────────────────────────────────────────────────

def score_relevance(pred_calls: List[Dict[str, Any]],
                    golden_answers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Name-only match for the ToolEyes 'relevance' metric.

    ToolEyes GAs typically carry empty params (the benchmark only asks
    whether the model picked an appropriate tool). Anything name-equal to a
    GA is considered correct.
    """
    if not golden_answers:
        correct = (len(pred_calls) == 0)
        return {"correct": correct, "score": 1.0 if correct else 0.0,
                "method": "name_match"}
    gt_names = {_ga_name(ga) for ga in golden_answers}
    pred_names = {pc.get("name", "") for pc in pred_calls}
    hit = bool(gt_names & pred_names)
    return {"correct": hit, "score": 1.0 if hit else 0.0,
            "method": "name_match"}


# ────────────────────────────────────────────────────────────────
# Score one prediction record
# ────────────────────────────────────────────────────────────────

def score_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch by sample eval_config. All branches deterministic.

    Samples whose original eval_config.method is "gpt_judge" are scored
    without an LLM:
      - metric == "relevance"          -> name-only match (ToolEyes)
      - metric == "complete_accuracy"  -> exact match    (ToolAlpaca)
    """
    eval_cfg = record.get("eval_config") or {}
    method = eval_cfg.get("method", "exact_match")
    metrics = eval_cfg.get("metrics") or ["complete_accuracy"]
    metric = metrics[0] if metrics else "complete_accuracy"

    pred = record.get("prediction") or {}
    pred_calls = pred.get("tool_calls") or []
    gas = record.get("golden_answers") or []

    if method == "exact_match":
        return score_exact_match(pred_calls, gas, benchmark=record.get("benchmark", ""))

    if method == "rule_based":
        return score_rule_based(pred_calls, gas)

    if method == "gpt_judge":
        if metric == "relevance":
            return score_relevance(pred_calls, gas)
        return score_exact_match(pred_calls, gas)

    # Unknown method → exact match as safest default
    return score_exact_match(pred_calls, gas)
