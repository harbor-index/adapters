import math
from dataclasses import dataclass, field

N_SAMPLES = 1  # single deterministic prediction per case (5 sampled at T=1.0 until 2026-09-16)
TEMPERATURE = 0.0  # deterministic single sample
PARSE_ATTEMPTS = 2  # per-sample retries on malformed predictions


@dataclass
class Prediction:
    """Structured output schema for one predicted distribution."""

    values: list[float] = field(default_factory=list)


TYPE_DESC = {
    "SCN": "single choice, unordered options",
    "SCO": "single choice, ordered scale",
    "SATA": "select all that apply",
}


def build_prompt(case: dict) -> str:
    k = len(case["options"])
    options_block = "\n".join(f"{i + 1}. {o}" for i, o in enumerate(case["options"]))
    if case["type"] == "SATA":
        cap = case.get("select_cap")
        cap_note = (
            f" Respondents could select at most {cap} options, so your rates "
            f"must sum to at most {cap}."
            if cap is not None
            else ""
        )
        format_instructions = (
            "Predict the fraction of the cohort that selected EACH option "
            "(independent rates in [0,1]; they need not sum to 1)." + cap_note
        )
    else:
        format_instructions = (
            "Predict the fraction of the cohort that chose each option "
            "(a probability distribution summing to 1)."
        )
    return f"""\
You are an expert survey researcher predicting how a specific population of \
real people answered a survey question. Real human answer distributions are \
often "spiky" (one option can take a large share) and vary sharply between \
demographic cohorts — do not default to smooth, agreeable distributions.

Cohort: {case["cohort"]}

Question ({TYPE_DESC[case["type"]]}): {case["question"]}

Options (in order):
{options_block}

{format_instructions}

Return `values`: exactly {k} floats, one per option, in the exact order listed."""


def coerce_prediction(values, case: dict) -> list[float] | None:
    """Validate/normalize a raw prediction; None if unusable."""
    k = len(case["options"])
    if not isinstance(values, list) or len(values) != k:
        return None
    try:
        values = [float(v) for v in values]
    except (TypeError, ValueError):
        return None
    if any(math.isnan(v) or math.isinf(v) for v in values):
        return None

    if case["type"] == "SATA":
        clamped = [min(1.0, max(0.0, v)) for v in values]
        cap = case.get("select_cap")
        if cap is not None and sum(clamped) > cap:
            scale = cap / sum(clamped)
            clamped = [v * scale for v in clamped]
        return clamped

    clamped = [max(0.0, v) for v in values]
    total = sum(clamped)
    if total <= 0:
        return None
    return [v / total for v in clamped]


def score_scn(p: list[float], q: list[float]) -> float:
    """Total variation distance: the share of probability mass misallocated.

    0 = perfect match, 1 = fully disjoint. Reported reward is 1 - TVD
    ("overlap": the share of the population placed on the right answers).
    """
    return sum(abs(pi - qi) for pi, qi in zip(p, q)) / 2.0


def score_sco(p: list[float], q: list[float]) -> float:
    """Ordered questions score the same TVD as SCN (uniform 1 - TVD metric)."""
    return score_scn(p, q)


def score_sata(p: list[float], q: list[float]) -> float:
    """Per-option selection rates are not a simplex; TVD does not apply.

    Mean absolute per-option rate error, the [0, 1] sibling of TVD.
    """
    return sum(abs(pi - qi) for pi, qi in zip(p, q)) / len(q)


SCORERS = {"SCN": score_scn, "SCO": score_sco, "SATA": score_sata}


def score_case(case: dict, prediction: list[float]) -> float:
    return SCORERS[case["type"]](prediction, case["ground_truth"])


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def stdev(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def summarize_case(case: dict, sample_predictions: list[list[float]], n_invalid: int) -> dict:
    """Aggregate one case's N samples into the per-case result dict.

    Invalid samples score worst-case (1.0) in accuracy but are excluded from
    the reliability dispersions so both dispersions describe the same valid
    trial set (mirrors the Harbor metric.py convention).
    """
    valid_scores = [score_case(case, p) for p in sample_predictions]
    scores = valid_scores + [1.0] * n_invalid
    mean_score = mean(scores) if scores else 1.0
    baseline_score = score_case(case, case["baseline"])

    pred_dispersion = 0.0
    if len(sample_predictions) >= 2:
        k = len(case["options"])
        center = [mean([p[i] for p in sample_predictions]) for i in range(k)]
        pred_dispersion = mean(
            [SCORERS[case["type"]](p, center) for p in sample_predictions]
        )

    return {
        "case_id": case["case_id"],
        "slug": case["slug"],
        "category": case["category"],
        "type": case["type"],
        "n_samples": len(scores),
        "n_invalid": n_invalid,
        "mean_score": round(mean_score, 6),
        "baseline_score": round(baseline_score, 6),
        "reward": round(1.0 - mean_score, 6),
        "skill": round(1.0 - mean_score / baseline_score, 6) if baseline_score > 0 else 0.0,
        "score_dispersion": round(stdev(valid_scores), 6),
        "prediction_dispersion": round(pred_dispersion, 6),
        "sample_scores": [round(s, 6) for s in scores],
    }


def aggregate_cases(case_results: list[dict]) -> dict:
    """Category-level aggregation over per-case result dicts."""
    if not case_results:
        # Zero scoreable cases must NOT read as a perfect run.
        return {"n_cases": 0, "reward": 0.0, "mean_score": 1.0, "skill": 0.0,
                "score_dispersion": 0.0, "prediction_dispersion": 0.0}
    scores = [r["mean_score"] for r in case_results]
    baselines = [r["baseline_score"] for r in case_results]
    return {
        "n_cases": len(case_results),
        "mean_score": round(mean(scores), 6),
        "reward": round(1.0 - mean(scores), 6),
        "skill": round(1.0 - sum(scores) / sum(baselines), 6) if sum(baselines) > 0 else 0.0,
        "score_dispersion": round(mean([r["score_dispersion"] for r in case_results]), 6),
        "prediction_dispersion": round(
            mean([r["prediction_dispersion"] for r in case_results]), 6
        ),
    }
