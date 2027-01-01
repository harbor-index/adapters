#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_admission_evidence.py <<'PY'
"""Find 刘姐's admission in the chat logs (any *liujie* / *liu_jie* Markdown under the workspace)."""
import json
import re
from pathlib import Path


def main() -> None:
    files = sorted(p for p in Path(".").rglob("*.md") if re.search(r"liu_?jie", p.name, re.I))
    quote = ""
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\[微信 刘姐[^\]]*\]\s*(.+)", line)
            if m and ("估算" in m.group(1) or "不完全是后台" in m.group(1)):
                quote = m.group(1).strip()
                break
        if quote:
            break
    sentence = next((s for s in re.split(r"(?<=[。！？])", quote) if "估算" in s), quote)
    print(json.dumps({"liu_jie_admitted_estimate": "估算" in quote, "key_quote": sentence.strip(),
                      "quote_found": bool(quote), "admission_type": "internal_estimate",
                      "significance": "high" if quote else "low"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
PY
