"""Extract one model's UTF-8 artifacts from the published parity bundles."""

import argparse
import hashlib
import json
from pathlib import Path


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "source", type=Path, help="Downloaded adapters/railbound folder"
    )
    parser.add_argument("model", choices=["mini", "strong"])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for line in (args.source / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        hashes[name] = digest
    rounds = 3 if args.model == "mini" else 2
    for side in ("original", "harbor"):
        for i in range(1, rounds + 1):
            key = f"{side}_parity/{args.model}_trial{i}.json"
            payload = (args.source / key).read_bytes()
            if hashlib.sha256(payload).hexdigest() != hashes[key]:
                raise ValueError(f"Checksum mismatch: {key}")
            for rel, value in json.loads(payload).items():
                dest = (args.output / rel).resolve()
                if not dest.is_relative_to(args.output.resolve()) or ":" in rel:
                    raise ValueError(rel)
                data = value.encode("utf8")
                if dest.exists() and dest.read_bytes() != data:
                    raise ValueError(f"Different values for shared path: {rel}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)


if __name__ == "__main__":
    main()
