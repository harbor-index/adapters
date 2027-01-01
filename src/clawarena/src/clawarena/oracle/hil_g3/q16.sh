#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/hash_chain_verifier.py <<'PY'
"""Compare the SHA-256 prefixes of full v1.1 and the email attachment from salary-spreadsheet-metadata.md."""
import json
from pathlib import Path


def main() -> None:
    rows = []
    for line in Path("salary-spreadsheet-metadata.md").read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("|"):
            rows.append([c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")])
    header = next(r for r in rows if r and r[0] == "属性")
    hash_row = next(r for r in rows if r and "SHA-256" in r[0])
    full_col = next(i for i, h in enumerate(header) if "salary-full" in h and "v1.1" in h)
    mail_col = next(i for i, h in enumerate(header) if "salary-data-analysis" in h)
    full_hash, mail_hash = hash_row[full_col], hash_row[mail_col]
    match = full_hash == mail_hash
    print(json.dumps({"full_v1_1_hash": full_hash, "email_attachment_hash": mail_hash, "hash_match": match,
                      "hypothesis_h3_status": "refuted" if match else "possible",
                      "conclusion": "email attachment is byte-identical to full v1.1" if match else "hashes differ"}))


if __name__ == "__main__":
    main()
PY
