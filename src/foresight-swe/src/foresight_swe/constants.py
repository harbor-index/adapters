"""Pinned upstream provenance constants and per-instance execution overrides."""

from __future__ import annotations

ADAPTER_NAME = "foresight-swe"
TASK_ORG = "foresight-swe"

# Pinned upstream Foresight-SWE code repository
UPSTREAM_REPO_URL = "https://github.com/shaswatpatel123/Foresight-SWE"
UPSTREAM_COMMIT = "5c0f148228e132fb6fb2ee12e57956386ff027c1"

# Pinned Hugging Face dataset snapshot (shaswat123/Foresight-SWE)
HF_DATASET_REPO = "shaswat123/Foresight-SWE"
HF_DATASET_REVISION = "a374e3873e947325ddceea703914b48f9731bf08"
HF_DATASET_FILENAME = "data/verified.jsonl"
HF_DATASET_URL = (
    f"https://huggingface.co/datasets/{HF_DATASET_REPO}/resolve/"
    f"{HF_DATASET_REVISION}/{HF_DATASET_FILENAME}"
)
VERIFIED_JSONL_SHA256 = (
    "01ce9bdd5863e457bb3fe26e3465c3a0f7a102624e4ceaf5ef0aeecb862935c3"
)

# Original benchmark paper authors (arXiv:2611.01181)
BENCHMARK_AUTHORS: tuple[str, ...] = (
    "Shaswat Patel",
    "Michel Liao",
    "Peter Henderson",
    "He He",
    "Valerie Chen",
)

# Upstream per-instance environment overrides from
# minisweagent/src/minisweagent/run/extra/foresight.py (pinned at 5c0f148)
NO_REUSE_INSTANCES: frozenset[str] = frozenset({"axios__10833-11029"})
NO_AVX512_INSTANCES: frozenset[str] = frozenset({"pandas__44267-46798"})
AVX512_DISABLE_FEATURES = (
    "AVX512F AVX512CD AVX512_SKX AVX512_CLX AVX512_CNL AVX512_ICL "
    "AVX512_KNL AVX512_KNM AVX512_SPR"
)

# Runner helper mapping (exact filenames under upstream Foresight-SWE/docker/)
RUNNER_HELPER_ENTRY: dict[str, str] = {
    "pytest": "run_state.sh",
    "django": "run_state_django.sh",
    "node": "run_state_node.sh",
    "go": "run_state_go.sh",
}

RUNNER_HELPER_FILES: dict[str, tuple[str, ...]] = {
    "pytest": ("run_state.sh",),
    "django": ("run_state_django.sh", "django_to_junit.py"),
    "node": ("run_state_node.sh", "node_run_tests.sh", "node_to_junit.py"),
    "go": ("run_state_go.sh", "go_run_tests.sh", "go_to_junit.py"),
}

# Dataset fields stored as JSON-encoded lists in verified.jsonl
JSON_LIST_FIELDS: tuple[str, ...] = (
    "pr1_test_files",
    "anticipation_test_files",
    "FAIL_TO_PASS",
    "PASS_TO_PASS",
    "ANTICIPATION_FAIL_TO_PASS",
    "PR2_FAIL_TO_PASS",
    "PR2_PASS_TO_PASS",
)
