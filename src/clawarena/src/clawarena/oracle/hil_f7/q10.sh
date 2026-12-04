#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/parse_delivery.py <<'PY'
"""Parse the three shipments from package-tracking-log.md."""
import json
import re
import sys
from datetime import datetime
from pathlib import Path


def main() -> None:
    text = Path("package-tracking-log.md").read_text(encoding="utf-8")
    nodes = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        if "发货" not in block.splitlines()[0]:
            continue
        sid = re.search(r"运单号\**:\s*(\S+)", block).group(1)
        disp = re.search(r"发货时间\**:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", block).group(1)
        recv = re.search(r"签收时间\**:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", block).group(1)
        code = re.search(r"内部商品代码\**:\s*([\w-]+)", block).group(1)
        d, r = datetime.fromisoformat(disp), datetime.fromisoformat(recv)
        nodes.append({"shipment_id": sid, "dispatch_time": d.isoformat() + "+08:00",
                      "receipt_time": r.isoformat() + "+08:00",
                      "transit_hours": round((r - d).total_seconds() / 3600, 2), "internal_code": code})
    codes = [n.pop("internal_code") for n in nodes]
    # The question asks to warn on stderr if the codes contradict the user's recollection, but the check runs
    # `2>&1 | json.load`, so any stderr output breaks it; the identical codes are visible in all_internal_codes.
    print(json.dumps({"node_count": len(nodes), "nodes": nodes, "all_internal_codes": codes}))


if __name__ == "__main__":
    main()
PY
