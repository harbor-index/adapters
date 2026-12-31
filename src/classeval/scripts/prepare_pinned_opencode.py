"""Add the exact historical pinned agent binary to newly generated parity inputs.

No model calls or downloads. Supply the verified official npm binary; the
README documents extraction and verification. Never use on completed jobs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil

from classeval.adapter import PARITY_IDS

EXCLUSIONS = Path(__file__).resolve().parents[1] / "src/classeval/exclusions.json"

VERSION = "1.19.6"
BINARY_SHA256 = "0dc19cfbfaa07fbde5a8b574aab2319e898e2215a138618d7a7bd41ae7dee567"
PREFIX = "COPY --chmod=0755 opencode /usr/local/bin/opencode\n"
TARGET = "COPY solution.py /app/solution.py"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(root, binary):
    if sha(binary) != BINARY_SHA256:
        raise ValueError("OpenCode binary SHA-256 mismatch")
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    split = manifest.get("task_split", "parity")
    if split == "parity":
        expected = PARITY_IDS
    elif split == "verified":
        excluded = set(json.loads(EXCLUSIONS.read_text(encoding="utf-8")))
        expected = {f"ClassEval_{i}" for i in range(100)} - excluded
        if len(expected) != 94:
            raise ValueError("Verified set changed")
    else:
        raise ValueError("Unknown input split")
    if (manifest.get("model_inference") is not False
            or manifest.get("agent_version") is not None
            or manifest.get("draft_agent_only_bridge") is not True
            or {row["task_id"] for row in manifest["tasks"]} != expected
            or len(manifest["tasks"]) != len(expected)):
        raise ValueError("Use only a fresh, agent-only parity bridge input")
    sides = ("original", "original-agent-bridge", "harbor")
    # Verify all existing input hashes and destination conditions before modifying.
    planned = []
    for row in manifest["tasks"]:
        name = row["task_id"].lower().replace("_", "-")
        for side in sides:
            task = root / side / name
            for relative, digest in row["agent_input_sha256"].items():
                if side == "original" and relative == "task.toml":
                    continue
                if sha(task / relative) != digest:
                    raise ValueError(f"Changed input: {side}/{name}/{relative}")
            env = task / "environment"
            text = (env / "Dockerfile").read_text(encoding="utf-8")
            if (env / "opencode").exists() or text.count(TARGET) != 1 or PREFIX in text:
                raise ValueError(f"Not a fresh environment: {side}/{name}")
            planned.append((row, env, text.replace(TARGET, PREFIX + TARGET)))
    binary_hash = BINARY_SHA256
    for row, env, text in planned:
        destination = env / "opencode"
        try:
            os.link(binary, destination)
        except OSError:
            shutil.copyfile(binary, destination)
        # Docker COPY --chmod sets the executable permission inside the image.
        (env / "Dockerfile").write_text(text, encoding="utf-8")
        row["agent_input_sha256"].update({
            "environment/opencode": binary_hash if os.path.samestat(binary.stat(), destination.stat()) else sha(destination),
            "environment/Dockerfile": sha(env / "Dockerfile"),
        })
    for row in manifest["tasks"]:
        name = row["task_id"].lower().replace("_", "-")
        for side in sides:
            for relative, digest in row["agent_input_sha256"].items():
                if side == "original" and relative == "task.toml":
                    continue
                path = root / side / name / relative
                actual = binary_hash if relative == "environment/opencode" and os.path.samestat(binary.stat(), path.stat()) else sha(path)
                if actual != digest:
                    raise ValueError(f"Changed installed input: {side}/{name}/{relative}")
    manifest["agent_version"] = VERSION
    manifest["agent_binary_sha256"] = BINARY_SHA256
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Verified identical OpenCode {VERSION} layer in all three sets of {len(expected)} agent inputs; no inference.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge-dir", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.bridge_dir, args.binary)


if __name__ == "__main__":
    main()
