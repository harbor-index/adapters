"""The vendored upstream files are byte-identical to THU-KEG/AgentIF@1a117691."""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml

from agentif.adapter import load_judge_config

UPSTREAM = Path(__file__).resolve().parents[1] / "src" / "agentif" / "upstream"

PINNED = {
    "code4eval/0.prediction_api.py": "0809d32c3b588bd70636b7dee0ce9fad4251eadc5acc929376b513763d30941c",
    "code4eval/1.evaluation_api.py": "7583df514508bc4c72eeb92b5b7755a41386e9d7fc58bc4f28a8532f4e2740b1",
    "code4eval/model.py": "f45192401b2e84115a4f2d2bafe0fc47df4af8ab142c6bfda65dee93d29a50fe",
    "code4eval/cache.py": "f9c88e9ea7e472e80b123df0a9b9d4bc2fc87c1cb4eebcc1cb84cf262d497a6c",
    "judge_gpt-5.6-luna.yaml": "f8f7a40af55399e17502f97cadfbe3170b2daaf93be6b77b7251e3291467246d",
    "LICENSE": "84067e79e49989ea3ec83b6ae0f16aed70927a6ce5d2d3c529035e542094a371",
    "DATA_LICENSE": "bae01229bd01153a7fe3305da9c970047d2b2bd6c807b2ed13858906e97c1abf",
}


def test_vendored_files_match_pins():
    for rel, sha in PINNED.items():
        assert hashlib.sha256((UPSTREAM / rel).read_bytes()).hexdigest() == sha, rel


def test_judge_config_parse_matches_yaml():
    parsed = yaml.safe_load((UPSTREAM / "judge_gpt-5.6-luna.yaml").read_text())
    ours = load_judge_config()
    for key, value in ours.items():
        assert parsed[key] == value, key
