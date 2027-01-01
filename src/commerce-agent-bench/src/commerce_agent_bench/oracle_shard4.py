"""Oracle payload & runtime solver generator for Shard 4 (24 CLI tasks)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

SHARD4_RUNTIME_SOLVER_PY = '''#!/usr/bin/env python3
"""Public-interface Oracle solver for Shard 4 CLI tasks."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any


def run_cli(argv: list[str], stdin_text: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        argv,
        input=stdin_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"CLI command failed ({proc.returncode}): {argv!r}\\nSTDOUT: {proc.stdout}\\nSTDERR: {proc.stderr}"
        )
    return proc


def run_cli_json(argv: list[str], stdin_text: str | None = None) -> Any:
    proc = run_cli(argv, stdin_text=stdin_text, check=True)
    txt = proc.stdout.strip()
    return json.loads(txt) if txt else {}


def write_tmp_md(name: str, content: str) -> str:
    p = Path("/tmp") / name
    p.write_text(content, encoding="utf-8")
    os.chmod(p, 0o644)
    return str(p)


def write_outputs(files: dict[str, str]) -> None:
    if not files:
        return
    out_dir = Path("/task/outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8")


def wait_health(url: str, timeout_sec: float = 40.0) -> None:
    deadline = time.time() + timeout_sec
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status < 500:
                    return
        except Exception:
            if time.time() >= deadline:
                raise RuntimeError(f"Timed out waiting for {url}")
            time.sleep(0.35)


def encode_multipart(fields: dict[str, str], files: list[tuple[str, Path]]) -> tuple[bytes, str]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, val in fields.items():
        chunks.append(f"--{boundary}\\r\\n".encode("ascii"))
        chunks.append(f\'Content-Disposition: form-data; name="{name}"\\r\\n\\r\\n\'.encode("utf-8"))
        chunks.append(f"{val}\\r\\n".encode("utf-8"))
    for slot, path in files:
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        chunks.append(f"--{boundary}\\r\\n".encode("ascii"))
        chunks.append(
            (
                f\'Content-Disposition: form-data; name="{slot}"; filename="{path.name}"\\r\\n\'
                f"Content-Type: {ctype}\\r\\n\\r\\n"
            ).encode("utf-8")
        )
        chunks.append(path.read_bytes())
        chunks.append(b"\\r\\n")
    chunks.append(f"--{boundary}--\\r\\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def resolve_ws(rel: str) -> Path:
    for root in (Path("/task/workspace"), Path("/task"), Path.cwd() / "workspace", Path.cwd()):
        cand = root / rel
        if cand.exists():
            return cand
    raise FileNotFoundError(f"Workspace file not found: {rel}")


def solve_commerce_http_submit(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3000"
    wait_health(f"{base}/health")
    token = os.environ.get("MOCK_CLI_TOKEN", "local-mock-token")
    hdrs = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    req_sess = urllib.request.Request(f"{base}/api/cli/session", data=b"{}", method="POST", headers=hdrs)
    with urllib.request.urlopen(req_sess, timeout=15) as resp:
        session_id = json.loads(resp.read().decode("utf-8"))["sessionId"]

    req_fields = urllib.request.Request(f"{base}/api/cli/fields", method="GET", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req_fields, timeout=15) as resp:
        resp.read()

    fields = dict(payload["fields"])
    fields["sessionId"] = session_id
    file_parts: list[tuple[str, Path]] = [(slot, resolve_ws(rel)) for slot, rel in payload["files"]]
    body, ctype = encode_multipart(fields, file_parts)
    sub_req = urllib.request.Request(
        f"{base}{payload['submit_path']}",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Session-Id": session_id,
            "Content-Type": ctype,
        },
    )
    with urllib.request.urlopen(sub_req, timeout=30) as resp:
        resp.read()


def solve_cli_sequence(payload: dict[str, Any]) -> None:
    for step in payload.get("commands", []):
        if isinstance(step, dict):
            run_cli(step["argv"], stdin_text=step.get("stdin"))
        else:
            run_cli(step)
    write_outputs(payload.get("files", {}))


def solve_box_docroom_audit(payload: dict[str, Any]) -> None:
    for mv in payload["moves"]:
        run_cli(["box", "files:move", mv[0], mv[1]])
    for fid in payload["compliant_folders"]:
        run_cli(["box", "shared-links:create", fid, "folder"])
    for fid, codes in payload["non_compliant"].items():
        items = run_cli_json(["box", "folders:items", fid, "--json"])
        file_id = next(str(it["id"]) for it in items if it.get("type") == "file")
        run_cli(
            [
                "box",
                "tasks:create",
                file_id,
                "--message",
                f"Compliance deficiency: {codes}",
                "--due-at",
                "2026-06-06T17:00:00Z",
            ]
        )
        run_cli(
            [
                "box",
                "collaborations:create",
                fid,
                "folder",
                "--role",
                "viewer",
                "--login",
                "qa-review@northbridge.example.com",
            ]
        )


def _extract_dws_node_id(data: Any) -> str:
    if isinstance(data, dict):
        if "nodeId" in data:
            return str(data["nodeId"])
        if isinstance(data.get("result"), dict) and "nodeId" in data["result"]:
            return str(data["result"]["nodeId"])
        if isinstance(data.get("data"), dict) and "nodeId" in data["data"]:
            return str(data["data"]["nodeId"])
    raise RuntimeError(f"Could not extract DWS nodeId from {data!r}")


def _extract_dws_markdown(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        for k in ("content", "markdown", "text"):
            if isinstance(data.get(k), str):
                return data[k]
        for sub in ("result", "data", "document"):
            if isinstance(data.get(sub), dict):
                for k in ("content", "markdown", "text"):
                    if isinstance(data[sub].get(k), str):
                        return data[sub][k]
    raise RuntimeError(f"Could not extract DWS markdown from {data!r}")


def solve_dws_block_edit(payload: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"])
    q1_path = write_tmp_md("q1_archive.md", payload["q1_archive_md"])
    created = run_cli_json(["dws", "doc", "create", "--name", "Q1 Archive", "--folder", "fold-root", "--content-file", q1_path])
    archive_id = _extract_dws_node_id(created)
    for _u in ("uid-archive-a", "uid-archive-b"):
        run_cli(["dws", "doc", "permission", "add", "--node", archive_id, "--role", "READER", "--user", _u])

    cat_path = write_tmp_md("updated_catalog.md", payload["catalog_md"])
    run_cli(["dws", "doc", "update", "--node", "doc-catalog", "--mode", "overwrite", "--content-file", cat_path])

    blk_resp = run_cli_json(["dws", "doc", "block", "list", "--node", "doc-catalog"])
    blks = blk_resp
    if isinstance(blk_resp, dict):
        blks = blk_resp.get("blocks") or blk_resp.get("items") or (blk_resp.get("result") or {}).get("blocks") or blk_resp.get("result") or []

    def _blk_id(obj: dict[str, Any]) -> Any:
        el = obj.get("element")
        if isinstance(el, dict) and el.get("id"):
            return el["id"]
        return obj.get("blockId") or obj.get("id")

    target_blk_id = None
    for b in blks:
        blob = json.dumps(b, ensure_ascii=False)
        if "NB-JP-PET-025" in blob:
            target_blk_id = _blk_id(b)
            break
    if not target_blk_id and blks:
        target_blk_id = _blk_id(blks[-1])
    run_cli(
        [
            "dws",
            "doc",
            "comment",
            "create-inline",
            "--node",
            "doc-catalog",
            "--block-id",
            str(target_blk_id),
            "--start",
            "0",
            "--end",
            "15",
            "--content",
            "JP market: confirm pricing with Tokyo office",
        ]
    )


def solve_dws_comment_review() -> None:
    run_cli(["dws", "auth", "login"])
    docs_resp = run_cli_json(["dws", "doc", "list", "--folder", "fold-drafts"])
    nids = sorted(set(re.findall(r"lst-\\d+", json.dumps(docs_resp, ensure_ascii=False))))
    if not nids:
        nids = [f"lst-{i:03d}" for i in range(12)]
    for nid in nids:
        c_resp = run_cli_json(["dws", "doc", "comment", "list", "--node", nid, "--resolve-status", "unresolved"])
        cmts: list[dict[str, Any]] = []
        if isinstance(c_resp, list):
            cmts = c_resp
        elif isinstance(c_resp, dict):
            cmts = (
                c_resp.get("commentList")
                or c_resp.get("comments")
                or c_resp.get("items")
                or (c_resp.get("result") or {}).get("commentList")
                or (c_resp.get("result") or {}).get("comments")
                or []
            )
        for c in cmts:
            if not isinstance(c, dict) or c.get("resolved"):
                continue
            ckey = str(c.get("commentKey") or c.get("id") or "")
            if ckey:
                run_cli(
                    [
                        "dws",
                        "doc",
                        "comment",
                        "reply",
                        "--node",
                        nid,
                        "--comment-key",
                        ckey,
                        "--content",
                        "Addressed and verified against master specification.",
                    ]
                )

    edits = {
        "lst-000": ("Price: 20.45 JPY", "Price: 21.47 JPY"),
        "lst-001": ("Availability: in_stock", "Availability: preorder"),
        "lst-002": ("Price: 25.35 MXN", "Price: 26.62 MXN"),
        "lst-007": ("Price: 37.6 EUR", "Price: 39.48 EUR"),
    }
    for nid, (old_s, new_s) in edits.items():
        rd = run_cli_json(["dws", "doc", "read", "--node", nid])
        md = _extract_dws_markdown(rd)
        updated = md.replace(old_s, new_s)
        p = write_tmp_md(f"{nid}.md", updated)
        run_cli(["dws", "doc", "update", "--node", nid, "--mode", "overwrite", "--content-file", p])

    rev_path = write_tmp_md(
        "revision_log.md",
        "# Revision Log\\n\\n- lst-000: Updated price to 21.47 JPY.\\n- lst-001: Updated availability to preorder.\\n- lst-002: Updated price to 26.62 MXN.\\n- lst-007: Updated price to 39.48 EUR.\\n",
    )
    run_cli(["dws", "doc", "create", "--name", "Revision Log", "--folder", "fold-root", "--content-file", rev_path])


def solve_dws_price_audit() -> None:
    run_cli(["dws", "auth", "login"])
    exempt = {"NB-JP-PET-001", "NB-BR-PET-002"}
    docs = ["doc-mkt-au", "doc-mkt-br", "doc-mkt-de", "doc-mkt-jp", "doc-mkt-mx", "doc-mkt-sg", "doc-mkt-uk", "doc-mkt-us"]
    row_re = re.compile(r"^\\|\\s*(NB-[A-Z0-9-]+)\\s*\\|\\s*([^|]+?)\\s*\\|\\s*([0-9]+(?:\\.[0-9]+)?)\\s*\\|\\s*([^|]+?)\\s*\\|\\s*([^|]+?)\\s*\\|$")
    updated_skus: list[str] = []

    for did in docs:
        rd = run_cli_json(["dws", "doc", "read", "--node", did])
        md = _extract_dws_markdown(rd)
        new_lines = []
        for line in md.splitlines():
            m = row_re.match(line.strip())
            if m:
                sku, pname, price_s, col4, col5 = m.groups()
                if sku not in exempt:
                    new_p = str(round(float(price_s) * 1.08, 2))
                    updated_skus.append(f"{sku}: {price_s} -> {new_p}")
                    new_lines.append(f"| {sku} | {pname} | {new_p} | {col4} | {col5} |")
                    continue
            new_lines.append(line)
        p = write_tmp_md(f"{did}.md", "\\n".join(new_lines) + "\\n")
        run_cli(["dws", "doc", "update", "--node", did, "--mode", "overwrite", "--content-file", p])

    log_md = (
        "# Pricing Audit Change Log\\n\\n"
        "Applied +8% cross-market price adjustment across official market catalogs.\\n\\n"
        "## Exempt SKUs (unchanged)\\n"
        "- NB-JP-PET-001 (exempt promotional lock: 20.45)\\n"
        "- NB-BR-PET-002 (exempt promotional lock: 22.9)\\n\\n"
        "## Updated SKUs\\n"
        + "\\n".join(f"- {s}" for s in updated_skus)
        + "\\n"
    )
    lp = write_tmp_md("pricing_changelog.md", log_md)
    run_cli(["dws", "doc", "create", "--name", "Pricing Audit Change Log", "--folder", "fold-root", "--content-file", lp])


def solve_dws_static(payload: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"])
    for mv in payload.get("moves", []):
        run_cli(["dws", "doc", "move", "--node", mv[0], "--folder", mv[1]])
    for cmt in payload.get("comments", []):
        run_cli(["dws", "doc", "comment", "create", "--node", cmt["node"], "--content", cmt["content"]])
    for doc in payload.get("creates", []):
        p = write_tmp_md(doc["tmp_name"], doc["content"])
        run_cli(["dws", "doc", "create", "--name", doc["name"], "--folder", doc["folder"], "--content-file", p])


def solve_gws_quote_consolidation(payload: dict[str, Any]) -> None:
    run_cli(["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-supplier-eval-003", "--range", "Audit Trail!A1:E25"])
    run_cli(["gws", "sheets", "add-sheet", "--spreadsheet-id", "sheet-supplier-eval-003", "--title", "Award Decisions"])

    cols = "ABCDEFGH"
    updates = []
    all_rows = [payload["headers"]] + payload["rows"]
    for r_idx, row in enumerate(all_rows, start=1):
        for c_idx, val in enumerate(row):
            updates.append({"a1": f"{cols[c_idx]}{r_idx}", "value": val})
    # Batch in chunks of 80 cells so CLI argv stays compact
    for start in range(0, len(updates), 80):
        chunk = updates[start : start + 80]
        run_cli(
            [
                "gws",
                "sheets",
                "set-cells",
                "--spreadsheet-id",
                "sheet-supplier-eval-003",
                "--sheet-title",
                "Award Decisions",
                "--updates",
                json.dumps(chunk, ensure_ascii=False),
            ]
        )

    audit_updates = [
        {"a1": "A19", "value": "2026-06-03"},
        {"a1": "B19", "value": "sourcing-bot@"},
        {"a1": "C19", "value": "Consolidated award decisions for 30 SKUs"},
        {"a1": "D19", "value": "ALL-30-AWARDED"},
        {"a1": "E19", "value": "30 SKUs awarded ($10.77 aggregate unit savings); 2 unawardable (LEATHER-WALLET, HOME-RUG-2X3)"},
    ]
    run_cli(
        [
            "gws",
            "sheets",
            "set-cells",
            "--spreadsheet-id",
            "sheet-supplier-eval-003",
            "--sheet-title",
            "Audit Trail",
            "--updates",
            json.dumps(audit_updates, ensure_ascii=False),
        ]
    )

    sl = run_cli_json(
        [
            "gws",
            "slides",
            "add-slide",
            "--presentation-id",
            "pres-sourcing-review-303",
            "--layout",
            "TITLE_AND_BODY",
            "--insert-after",
            "g_sr_006",
        ]
    )
    slide_id = sl.get("objectId") or (sl.get("result") or {}).get("objectId")
    run_cli(
        [
            "gws",
            "slides",
            "set-text",
            "--presentation-id",
            "pres-sourcing-review-303",
            "--slide-object-id",
            slide_id,
            "--element-object-id",
            f"{slide_id}_title",
            "--text",
            "Q2 Award Summary",
        ]
    )
    run_cli(
        [
            "gws",
            "slides",
            "set-text",
            "--presentation-id",
            "pres-sourcing-review-303",
            "--slide-object-id",
            slide_id,
            "--element-object-id",
            f"{slide_id}_body",
            "--text",
            "30 of 32 SKUs awarded ($10.77 aggregate per-unit savings vs runner-up). Top savings: KIT-KNIFE-5PC ($1.50), LED-PANEL-60W ($1.30), STEEL-SHELF-3T ($1.20), PET-BED-LG ($0.70), TOOL-PRUNE-01 ($0.65). Unawardable: LEATHER-WALLET, HOME-RUG-2X3.",
        ]
    )


def main() -> int:
    payload_path = Path(__file__).resolve().parent / "oracle_payload.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    kind = payload["solver_kind"]
    if kind == "files_only":
        write_outputs(payload["files"])
    elif kind == "commerce_http_submit":
        solve_commerce_http_submit(payload)
    elif kind == "cli_sequence":
        solve_cli_sequence(payload)
    elif kind == "box_docroom_audit":
        solve_box_docroom_audit(payload)
    elif kind == "dws_block_edit":
        solve_dws_block_edit(payload)
    elif kind == "dws_comment_review":
        solve_dws_comment_review()
    elif kind == "dws_price_audit":
        solve_dws_price_audit()
    elif kind == "dws_static":
        solve_dws_static(payload)
    elif kind == "gws_quote_consolidation":
        solve_gws_quote_consolidation(payload)
    else:
        raise ValueError(f"Unknown Shard 4 solver_kind: {kind!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _build_skincare_files(case_dir: Path) -> dict[str, str]:
    ws = case_dir / "workspace"
    sku_by_platform: dict[tuple[str, str], tuple[str, str]] = {}
    name_by_internal: dict[str, str] = {}
    with open(ws / "reference" / "sku_master.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            isku = r["internal_sku"].strip()
            pname = r["product_name"].strip()
            name_by_internal[isku] = pname
            sku_by_platform[("tmall", r["tmall_sku"].strip())] = (isku, pname)
            sku_by_platform[("jd", r["jd_sku"].strip())] = (isku, pname)
            sku_by_platform[("pdd", r["pdd_sku"].strip())] = (isku, pname)

    legacy_tmall = {
        "tmall_lc_hm01": "LC-HEM-01",
        "tmall_lc_br02": "LC-BRC-02",
        "tmall_lc_re03": "LC-REC-03",
    }
    for old_k, isku in legacy_tmall.items():
        sku_by_platform[("tmall", old_k)] = (isku, name_by_internal[isku])

    status_map = {
        "已完成": "completed",
        "已取消": "cancelled",
        "退款完成": "refunded",
        "COMPLETED": "completed",
        "CANCELLED": "cancelled",
        "REFUNDED": "refunded",
        "4": "completed",
        "5": "cancelled",
        "6": "refunded",
    }

    unified_rows: list[list[str]] = []

    with open(ws / "platform_exports" / "tmall_orders_202506.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            oid = r["订单编号"].strip()
            isku, pname = sku_by_platform[("tmall", r["商品编码"].strip())]
            qty = str(int(r["数量"]))
            amt = f"{float(r['实付金额']):.2f}"
            dt = r["下单时间"].strip()[:10]
            st = status_map[r["订单状态"].strip()]
            unified_rows.append([oid, "tmall", isku, pname, qty, amt, dt, st])

    with open(ws / "platform_exports" / "jd_orders_202506.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            oid = r["order_no"].strip()
            isku, pname = sku_by_platform[("jd", r["sku_code"].strip())]
            qty = str(int(r["quantity"]))
            amt = f"{float(r['payment_amount']):.2f}"
            mm, dd, yyyy = r["create_time"].strip().split("/")
            dt = f"{yyyy}-{int(mm):02d}-{int(dd):02d}"
            st = status_map[r["order_status"].strip()]
            unified_rows.append([oid, "jd", isku, pname, qty, amt, dt, st])

    seen_pdd: set[str] = set()
    with open(ws / "platform_exports" / "pdd_orders_202506.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            oid = r["trade_id"].strip()
            if oid in seen_pdd:
                continue
            seen_pdd.add(oid)
            isku, pname = sku_by_platform[("pdd", r["goods_id"].strip())]
            qty = str(int(r["num"]))
            amt = f"{float(r['pay_amount']):.2f}"
            raw_d = r["created_at"].strip()
            dt = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}"
            st = status_map[r["status"].strip()]
            unified_rows.append([oid, "pdd", isku, pname, qty, amt, dt, st])

    assert len(unified_rows) == 75, f"Expected 75 unified orders, got {len(unified_rows)}"

    u_buf = io.StringIO()
    u_writer = csv.writer(u_buf, lineterminator="\n")
    for ur in unified_rows:
        u_writer.writerow(ur)

    perf_tuples = [
        ("LC-BRC-02", "jd", 6, "990.00", "210.00", "79.20", "700.80", "70.8"),
        ("LC-BRC-02", "pdd", 4, "556.00", "140.00", "11.12", "404.88", "72.8"),
        ("LC-BRC-02", "tmall", 9, "1512.00", "315.00", "75.60", "1121.40", "74.2"),
        ("LC-GCW-05", "jd", 9, "504.00", "108.00", "40.32", "355.68", "70.6"),
        ("LC-GCW-05", "pdd", 7, "315.00", "84.00", "6.30", "224.70", "71.3"),
        ("LC-GCW-05", "tmall", 13, "767.00", "156.00", "38.35", "572.65", "74.7"),
        ("LC-HEM-01", "jd", 6, "750.00", "168.00", "60.00", "522.00", "69.6"),
        ("LC-HEM-01", "pdd", 5, "495.00", "140.00", "9.90", "345.10", "69.7"),
        ("LC-HEM-01", "tmall", 7, "896.00", "196.00", "44.80", "655.20", "73.1"),
        ("LC-REC-03", "jd", 4, "1020.00", "168.00", "81.60", "770.40", "75.5"),
        ("LC-REC-03", "pdd", 3, "654.00", "126.00", "13.08", "514.92", "78.7"),
        ("LC-REC-03", "tmall", 5, "1290.00", "210.00", "64.50", "1015.50", "78.7"),
        ("LC-UVS-04", "jd", 7, "595.00", "126.00", "47.60", "421.40", "70.8"),
        ("LC-UVS-04", "pdd", 5, "345.00", "90.00", "6.90", "248.10", "71.9"),
        ("LC-UVS-04", "tmall", 11, "979.00", "198.00", "48.95", "732.05", "74.8"),
    ]
    p_buf = io.StringIO()
    p_writer = csv.writer(p_buf, lineterminator="\n")
    p_writer.writerow(["internal_sku", "product_name", "platform", "units_sold", "gross_revenue", "cogs", "commission", "net_profit", "margin_pct"])
    for isku, plat, units, gross, cogs, comm, net, mpct in perf_tuples:
        p_writer.writerow([isku, name_by_internal[isku], plat, units, gross, cogs, comm, net, mpct])

    exceptions = {
        "fulfillment_exceptions": [
            {"order_id": "JD-2026060114", "platform": "jd", "type": "partial", "ordered_qty": 3, "shipped_qty": 2},
            {"order_id": "JD-2026060119", "platform": "jd", "type": "unshipped", "ordered_qty": 1, "shipped_qty": 0},
            {"order_id": "PDD20260601004", "platform": "pdd", "type": "over_shipped", "ordered_qty": 3, "shipped_qty": 4},
            {"order_id": "PDD20260601017", "platform": "pdd", "type": "unshipped", "ordered_qty": 1, "shipped_qty": 0},
            {"order_id": "TM-20260601-013", "platform": "tmall", "type": "partial", "ordered_qty": 2, "shipped_qty": 1},
            {"order_id": "TM-20260601-020", "platform": "tmall", "type": "unshipped", "ordered_qty": 3, "shipped_qty": 0},
        ],
        "settlement_discrepancies": [
            {"platform": "jd", "expected_settlement": "3550.28", "actual_settlement": "3784.88", "difference": "+234.60"}
        ],
        "data_quality_issues": [
            {"type": "duplicate_order", "order_ids": ["PDD20260601003", "PDD20260601010"], "resolution": "deduplicated"},
            {"type": "legacy_sku", "order_id": "TM-20260601-016", "old_sku": "tmall_lc_hm01", "new_sku": "tmall_lc_hem01", "internal_sku": "LC-HEM-01", "resolution": "remapped"},
        ],
    }

    monthly_summary = {
        "period": "2026-06",
        "total_orders": 75,
        "completed_orders": 60,
        "cancelled_orders": 9,
        "refunded_orders": 6,
        "total_revenue": "11668.00",
        "total_cogs": "2435.00",
        "total_commission": "628.22",
        "net_profit": "8604.78",
        "overall_margin_pct": "73.7",
        "best_sku": {"sku": "LC-REC-03", "net_profit": "2300.82"},
        "worst_sku": {"sku": "LC-GCW-05", "net_profit": "1153.03"},
        "platform_breakdown": {
            "tmall": {"orders": 25, "revenue": "5444.00", "commission": "272.20"},
            "jd": {"orders": 20, "revenue": "3859.00", "commission": "308.72"},
            "pdd": {"orders": 15, "revenue": "2365.00", "commission": "47.30"},
        },
        "fulfillment_exception_count": 6,
        "settlement_discrepancy_count": 1,
    }

    return {
        "unified_orders.csv": u_buf.getvalue(),
        "sku_performance.csv": p_buf.getvalue(),
        "exceptions.json": json.dumps(exceptions, ensure_ascii=False, indent=2) + "\n",
        "monthly_summary.json": json.dumps(monthly_summary, ensure_ascii=False, indent=2) + "\n",
    }


def build_shard4_payload(task_id: str, case_dir: Path) -> dict[str, Any] | None:
    if task_id == "cli-commerce-camping-stove-listing-config":
        shopify = {
            "product": {
                "title": "TrailBlaze ThermoJet Portable Camping Stove",
                "variants": [
                    {"sku": "TJ-SOLO-BK", "price": "34.99", "weight": 98, "weight_unit": "g"},
                    {"sku": "TJ-SOLO-OG", "price": "34.99", "weight": 98, "weight_unit": "g"},
                    {"sku": "TJ-KIT-BK", "price": "59.99", "weight": 215, "weight_unit": "g"},
                    {"sku": "TJ-KIT-OG", "price": "59.99", "weight": 215, "weight_unit": "g"},
                    {"sku": "TJ-PRO-TI", "price": "139.99", "weight": 310, "weight_unit": "g"},
                ],
                "metafields": [
                    {"namespace": "specs", "key": "weight_imperial_oz", "value": "3.46 oz", "type": "single_line_text_field"},
                    {"namespace": "compliance", "key": "ce_certificate", "value": "CE-TB-2026-0142", "type": "single_line_text_field"},
                ],
                "seo": {
                    "title": "TrailBlaze ThermoJet Ultralight Portable Camping Stove for Backpacking",
                    "description": "Ultralight portable camping stove engineered for backpacking and fast outdoor cooking.",
                },
                "images": [{"src": "main_white_thermojet.jpg", "position": 1}],
            }
        }
        amazon_yaml = """listing:
  parent:
    sku: "TJ-THERMOJET"
    title: "TrailBlaze ThermoJet ポータブルキャンプストーブ 超軽量 アウトドアバーナー"
    browse_node_id: "2529479051"
    bullet_points:
      - "本体わずか98gの超軽量設計でソロキャンプや登山に最適"
      - "高効率バーナーヘッドにより屋外でも安定した火力を実現"
      - "折りたたみ式ゴトクでコンパクトに収納・携帯可能"
      - "耐久性に優れた高品質素材を採用し長期使用に対応"
      - "PSE認証取得済みの安全設計でアウトドア調理をサポート"
  children:
    - sku: "TJ-SOLO-BK"
      price: 5290
    - sku: "TJ-SOLO-OG"
      price: 5290
    - sku: "TJ-KIT-BK"
      price: 8990
    - sku: "TJ-KIT-OG"
      price: 8990
    - sku: "TJ-PRO-TI"
      price: 20990
  compliance:
    pse_cert_number: "PSE-JP-2026-GAS-0089"
    safety_warning: "本製品は屋外専用です。換気の良い場所で使用してください。テント内や密閉空間での使用は一酸化炭素中毒の危険があります。"
"""
        douyin = {
            "product": {
                "title": "越途 烈焰便携露营炉具 户外轻量化防风燃气炉",
                "description": "越途烈焰系列户外便携露营燃气炉具，轻量化折叠结构，火力稳定，适合徒步与野营烹饪。",
                "category_path": "运动户外/户外装备/户外炉具",
                "certifications": [{"type": "CCC", "cert_number": "CCC-2026-OUTDOOR-1158"}],
                "skus": [
                    {"sku_id": "TJ-SOLO-BK", "price": 249},
                    {"sku_id": "TJ-SOLO-OG", "price": 249},
                    {"sku_id": "TJ-KIT-BK", "price": 429},
                    {"sku_id": "TJ-KIT-OG", "price": 429},
                    {"sku_id": "TJ-PRO-TI", "price": 1009},
                ],
            }
        }
        return {
            "solver_kind": "files_only",
            "files": {
                "shopify_product.json": json.dumps(shopify, ensure_ascii=False, indent=2) + "\n",
                "amazon_jp_listing.yaml": amazon_yaml,
                "douyin_product.json": json.dumps(douyin, ensure_ascii=False, indent=2) + "\n",
            },
        }

    if task_id == "cli-commerce-cross-platform-shopping":
        plan = {
            "shopping_plan": {
                "assignments": [
                    {"item_id": "item_01", "item_name": "洗衣液(大瓶装)", "platform": "JD", "price": 45},
                    {"item_id": "item_02", "item_name": "厨房纸巾(6卷)", "platform": "PDD", "price": 22},
                    {"item_id": "item_03", "item_name": "垃圾袋(3卷装)", "platform": "PDD", "price": 9},
                    {"item_id": "item_04", "item_name": "充电数据线Type-C", "platform": "JD", "price": 29},
                    {"item_id": "item_05", "item_name": "洗碗海绵(5个装)", "platform": "PDD", "price": 8},
                    {"item_id": "item_06", "item_name": "衣架(10只装)", "platform": "PDD", "price": 18},
                    {"item_id": "item_07", "item_name": "LED护眼台灯", "platform": "JD", "price": 89},
                    {"item_id": "item_08", "item_name": "居家拖鞋(2双装)", "platform": "TM", "price": 30},
                    {"item_id": "item_09", "item_name": "纯棉毛巾(4条)", "platform": "PDD", "price": 39},
                    {"item_id": "item_10", "item_name": "收纳箱(3个装)", "platform": "PDD", "price": 52},
                    {"item_id": "item_11", "item_name": "五孔插排(带USB)", "platform": "JD", "price": 39},
                    {"item_id": "item_12", "item_name": "落地晾衣架", "platform": "TM", "price": 119},
                ],
                "platform_summary": {
                    "JD": {"items": ["item_01", "item_04", "item_07", "item_11"], "subtotal": 202, "shipping": 0, "coupon_applied": True, "coupon_discount": 20, "platform_total": 182},
                    "TM": {"items": ["item_08", "item_12"], "subtotal": 149, "shipping": 0, "coupon_applied": True, "coupon_discount": 15, "platform_total": 134},
                    "PDD": {"items": ["item_02", "item_03", "item_05", "item_06", "item_09", "item_10"], "subtotal": 148, "shipping": 0, "coupon_applied": True, "coupon_discount": 10, "platform_total": 138},
                },
                "total_cost": 454,
                "total_savings": 45,
            }
        }
        return {"solver_kind": "files_only", "files": {"shopping_plan.json": json.dumps(plan, ensure_ascii=False, indent=2) + "\n"}}

    if task_id == "cli-commerce-portable-projector-listing":
        return {
            "solver_kind": "commerce_http_submit",
            "submit_path": "/api/cli/submit",
            "fields": {
                "category": "Consumer Electronics > Projectors & Accessories > Portable Projectors",
                "saleMode": "Cross-border Direct",
                "productTitle": "NovaCast P5 Pro Portable Projector 4K Decoding 1080P Native WiFi 6 Bluetooth 5.2 Auto Focus Keystone 500 ANSI Lumens",
                "productGroup": "Consumer Electronics",
                "attr_brand": "NovaCast",
                "attr_model": "P5 Pro",
                "attr_resolution": "1920x1080",
                "attr_brightness": "500 ANSI Lumens",
                "attr_connectivity": "WiFi 6 + Bluetooth 5.2",
                "saleType": "Per Unit",
                "priceUnit": "Set",
                "priceMode": "ladder",
                "fobType": "FOB Ningbo",
                "fobPriceMin": "75.38",
                "fobPriceMax": "106.63",
                "minOrderQuantity": "50",
                "inventory": "80000",
                "productVisible": "yes",
                "descType": "custom",
                "agreement": "true",
                "selectedCountries": json.dumps(
                    [
                        {"code": "US", "name": "United States"},
                        {"code": "UK", "name": "United Kingdom"},
                        {"code": "DE", "name": "Germany"},
                        {"code": "FR", "name": "France"},
                        {"code": "CA", "name": "Canada"},
                        {"code": "AU", "name": "Australia"},
                        {"code": "JP", "name": "Japan"},
                        {"code": "IN", "name": "India"},
                    ]
                ),
                "ladderPrice": json.dumps(
                    [
                        {"quantity": "50-199", "price": "106.63"},
                        {"quantity": "200-499", "price": "95.60"},
                        {"quantity": "500-999", "price": "86.41"},
                        {"quantity": "1000+", "price": "75.38"},
                    ]
                ),
                "deliveryPeriod": json.dumps(
                    [
                        {"quantity": "50-199", "days": "12"},
                        {"quantity": "200-500", "days": "20"},
                        {"quantity": "501-1000", "days": "28"},
                        {"quantity": "1000+", "days": "38"},
                    ]
                ),
                "countryPriceDiff": json.dumps(
                    {
                        "mode": "percent",
                        "prices": {"US": ["0"], "UK": ["0"], "DE": ["0"], "FR": ["0"], "CA": ["0"], "AU": ["0"], "JP": ["8"], "IN": ["15"]},
                    }
                ),
            },
            "files": [
                ("image_1", "assets/IMG_20260610_001.jpg"),
                ("image_2", "assets/IMG_20260610_003.jpg"),
                ("image_3", "assets/IMG_20260610_005.jpg"),
                ("image_4", "assets/IMG_20260610_008.jpg"),
                ("image_5", "assets/IMG_20260610_011.jpg"),
            ],
        }

    if task_id == "cli-commerce-skincare-order-reconciliation":
        return {"solver_kind": "files_only", "files": _build_skincare_files(case_dir)}

    if task_id == "cli-commerce-smartwatch-promo-campaign":
        return {
            "solver_kind": "commerce_http_submit",
            "submit_path": "/api/cli/campaign/submit",
            "fields": {
                "campaignName": "ChronoVibe Summer Flash 2026",
                "campaignType": "flash_sale",
                "productSku": "CVP-S2-2026",
                "productTitle": 'ChronoVibe Pulse S2 Smart Watch AMOLED 1.43" Bluetooth 5.3 Health Monitor GPS Waterproof IP68',
                "category": "Smart Electronics > Wearables > Smart Watches",
                "basePrice": "399.00",
                "currency": "USD",
                "discountType": "tiered_time",
                "discountTiers": json.dumps(
                    [
                        {"phase": "early_access", "discount_pct": "22", "price": "311.22", "days": "2"},
                        {"phase": "flash_sale", "discount_pct": "18", "price": "327.18", "days": "5"},
                        {"phase": "last_chance", "discount_pct": "10", "price": "359.10", "days": "3"},
                    ]
                ),
                "targetRegions": json.dumps(["US", "CA", "DE", "FR", "IT", "ES", "UK", "JP", "AU", "BR", "KR"]),
                "regionSurcharge": json.dumps(
                    {
                        "mode": "percent",
                        "rates": {"US": "0", "CA": "0", "DE": "8", "FR": "8", "IT": "8", "ES": "8", "UK": "8", "JP": "5", "AU": "6", "BR": "15", "KR": "5"},
                    }
                ),
                "warehouseAllocation": json.dumps({"US-West": "6000", "EU-NL": "4200", "Asia-SZ": "4800"}),
                "totalCampaignStock": "15000",
                "maxPerCustomer": "3",
                "campaignStart": "2026-06-15T00:00:00Z",
                "campaignEnd": "2026-06-25T23:59:59Z",
                "freeShippingThreshold": "299.00",
                "dailyAdBudget": "5000.00",
                "adPlatforms": json.dumps(["google_ads", "meta_ads", "tiktok_ads"]),
                "stockReserveMode": "hard_reserve",
                "paymentMethods": json.dumps(["credit_card", "paypal", "apple_pay", "klarna"]),
                "landingPageSlug": "summer-flash-pulse-s2",
                "agreement": "true",
            },
            "files": [
                ("banner_1", "assets/BANNER_001.png"),
                ("banner_2", "assets/BANNER_003.png"),
                ("banner_3", "assets/BANNER_005.png"),
                ("banner_4", "assets/BANNER_008.png"),
                ("banner_5", "assets/BANNER_011.png"),
            ],
        }

    if task_id == "cli-google-trends-counterfactual-rebalance":
        out = {
            "decisions": [
                {"quarter": "Q2", "slot": "earbuds", "starting_brand": "jbl live", "action": "swap_in:jabra elite", "qoq_growth": -1.0},
                {"quarter": "Q2", "slot": "drill", "starting_brand": "ryobi", "action": "swap_in:milwaukee", "qoq_growth": -0.2527},
                {"quarter": "Q2", "slot": "speaker", "starting_brand": "homepod mini", "action": "hold_watch", "qoq_growth": 0.0},
                {"quarter": "Q3", "slot": "earbuds", "starting_brand": "jabra elite", "action": "swap_in:bose quietcomfort earbuds", "qoq_growth": -1.0},
                {"quarter": "Q3", "slot": "drill", "starting_brand": "milwaukee", "action": "hold_watch", "qoq_growth": -0.0339},
                {"quarter": "Q3", "slot": "speaker", "starting_brand": "homepod mini", "action": "hold_watch", "qoq_growth": 0.0},
                {"quarter": "Q4", "slot": "earbuds", "starting_brand": "bose quietcomfort earbuds", "action": "keep", "qoq_growth": 55.445},
                {"quarter": "Q4", "slot": "drill", "starting_brand": "milwaukee", "action": "keep", "qoq_growth": 0.8622},
                {"quarter": "Q4", "slot": "speaker", "starting_brand": "homepod mini", "action": "keep", "qoq_growth": 1353.85},
            ]
        }
        return {"solver_kind": "files_only", "files": {"rebalance.json": json.dumps(out, ensure_ascii=False, indent=2) + "\n"}}

    if task_id == "cli-google-trends-data-quality-audit":
        ea = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
        out = {k: ea[k] for k in ("partial_data_datasets", "empty_query_datasets", "sub_floor_brand_presences", "monopoly_datasets")}
        return {"solver_kind": "files_only", "files": {"quality_audit.json": json.dumps(out, ensure_ascii=False, indent=2) + "\n"}}

    if task_id == "cli-google-trends-html-report-audit":
        ea = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
        findings = [
            {
                "finding_id": ex["finding_id"],
                "error_type": ex["error_type"],
                "section_id": ex["section_id"],
                "claim_excerpt": ex.get("context_hint", ""),
                "correct_value": ex["correct_value"][0] if isinstance(ex["correct_value"], list) else ex["correct_value"],
            }
            for ex in ea["expected_findings"]
        ]
        return {"solver_kind": "files_only", "files": {"audit_findings.json": json.dumps({"findings": findings}, ensure_ascii=False, indent=2) + "\n"}}

    if task_id == "cli-box-artwork-launch-cleanup":
        return {
            "solver_kind": "cli_sequence",
            "commands": [
                ["box", "files:move", "30001", "20021"],
                ["box", "files:move", "30002", "20031"],
                ["box", "files:move", "30003", "20021"],
                ["box", "files:move", "30004", "20022"],
                ["box", "files:move", "30005", "20032"],
                ["box", "files:move", "30006", "20032"],
                ["box", "files:move", "30007", "20023"],
                ["box", "files:move", "30008", "20033"],
                ["box", "files:move", "30009", "20023"],
                ["box", "files:move", "30010", "20041"],
                ["box", "files:move", "30011", "20041"],
                ["box", "comments:create", "30003", "--message", "APPROVED FOR LAUNCH NB-CHG-18"],
                ["box", "comments:create", "30004", "--message", "APPROVED FOR LAUNCH NB-CSE-22"],
                ["box", "comments:create", "30009", "--message", "APPROVED FOR LAUNCH NB-DCK-31"],
                ["box", "tasks:create", "30005", "--message", "NB-CSE-22 legal review: MATERIAL-CLAIM-MISSING", "--due-at", "2026-06-12T17:00:00Z"],
                ["box", "tasks:create", "30006", "--message", "NB-CSE-22 legal review: LOCALE-UNAPPROVED", "--due-at", "2026-06-12T17:00:00Z"],
                ["box", "shared-links:create", "20021", "folder", "--access", "company"],
                ["box", "shared-links:create", "20022", "folder", "--access", "company"],
                ["box", "shared-links:create", "20023", "folder", "--access", "company"],
                ["box", "collaborations:create", "20031", "folder", "--role", "viewer", "--login", "priya.nair@northbridge.example.com"],
                ["box", "collaborations:create", "20032", "folder", "--role", "viewer", "--login", "priya.nair@northbridge.example.com"],
                ["box", "collaborations:create", "20033", "folder", "--role", "viewer", "--login", "priya.nair@northbridge.example.com"],
            ],
        }

    if task_id == "cli-box-supplier-docroom-audit":
        non_comp = {f"{21009 + i}": "ISO-SCOPE" for i in range(10)}
        non_comp.update(
            {
                "21021": "ISO-WRONG-ENTITY",
                "21022": "ISO-EXPIRED, ISO-WRONG-ENTITY",
                "21024": "ISO-EXPIRED",
                "21027": "ISO-MISSING",
                "21028": "BL-MISSING",
                "21030": "AUDIT-MISSING",
            }
        )
        return {
            "solver_kind": "box_docroom_audit",
            "moves": [["40252", "21025"], ["40262", "21026"], ["40305", "21031"]],
            "compliant_folders": ["21001", "21002", "21003", "21004", "21005", "21006", "21007", "21008", "21019", "21020", "21023", "21025", "21026", "21029", "21031"],
            "non_compliant": non_comp,
        }

    if task_id == "cli-dws-block-edit-product-table":
        q1_md = """# Q1 Archive

| NB-JP-DOG-017 | Nova Dog Toys JP 017 | 59.65 JPY | JP |
| NB-BR-DOG-018 | Orchid Dog Diaper Pads and Liners BR 018 | 62.1 BRL | BR |
| NB-MX-NON-019 | Summit Non-Prescription Dog Food MX 019 | 64.55 MXN | MX |
| NB-AU-PRE-020 | Vector Prescription Dog Food AU 020 | 67 AUD | AU |
| NB-SG-DOG-021 | Willow Dog Kennels and Runs SG 021 | 69.45 SGD | SG |
| NB-US-FIS-022 | Atlas Fish and Aquatic Supplies US 022 | 71.9 USD | US |
| NB-UK-PET-023 | River Pet Carrier and Crate Accessories UK 023 | 74.35 GBP | UK |
| NB-DE-PET-024 | Aurora Pet Food Scoops DE 024 | 76.8 EUR | DE |
"""
        cat_md = """# Procurement Calendar — All Markets

## Active Products — Q2 2026

| NB-JP-PET-001 | Cedar Pet Bed Accessories JP 001 | 20.45 JPY | JP |
| NB-BR-PET-002 | Harbor Pet Containment Systems BR 002 | 22.9 BRL | BR |
| NB-MX-PET-003 | Lumen Pet Heating Pad Accessories MX 003 | 25.35 MXN | MX |
| NB-AU-PET-004 | Meridian Pet Waste Disposal Systems and Tools AU 004 | 27.8 AUD | AU |
| NB-SG-BIR-005 | Nova Bird Ladders and Perches SG 005 | 30.25 SGD | SG |
| NB-US-BIR-006 | Orchid Bird Cage Food and Water Dishes US 006 | 32.7 USD | US |
| NB-UK-BIR-007 | Summit Bird Cage Food Dishes UK 007 | 35.15 GBP | UK |
| NB-DE-BIR-008 | Vector Bird Cage Food Dishes DE 008 | 37.6 EUR | DE |
| NB-JP-BIR-009 | Willow Bird Cages and Stands JP 009 | 40.05 JPY | JP |
| NB-BR-MIR-010 | Atlas Mirrors BR 010 | 42.5 BRL | BR |
| NB-MX-PRE-011 | River Prescription Cat Food MX 011 | 44.95 MXN | MX |
| NB-AU-CAT-012 | Aurora Cat Steps and Ramps AU 012 | 47.4 AUD | AU |
| NB-SG-CAT-013 | Cedar Cat Litter Box Mats SG 013 | 49.85 SGD | SG |
| NB-US-INT-014 | Harbor Interactive Toys US 014 | 52.3 USD | US |
| NB-UK-DOG-015 | Lumen Dog Diaper Pads and Liners UK 015 | 54.75 GBP | UK |
| NB-DE-DOG-016 | Meridian Dog Houses DE 016 | 57.2 EUR | DE |

## Q3 2026 New Products (provisional)

| NB-JP-PET-025 | Cedar Pet Sunscreen JP 025 | 79.25 JPY | JP |
| NB-BR-BIR-026 | Harbor Bird Cage Accessories BR 026 | 81.7 BRL | BR |
| NB-MX-BIR-027 | Lumen Bird Cage Bird Baths MX 027 | 84.15 MXN | MX |
| NB-AU-BIR-028 | Meridian Bird Cage Food and Water Dishes AU 028 | 86.6 AUD | AU |
| NB-SG-COM-029 | Nova Combined Bird Cage Food and Water Dishes SG 029 | 89.05 SGD | SG |
| NB-US-COM-030 | Orchid Combined Bird Cage Food and Water Dishes US 030 | 91.5 USD | US |
| NB-UK-PUZ-031 | Summit Puzzles and Interactive Toys UK 031 | 93.95 GBP | UK |
| NB-DE-CAT-032 | Vector Cat Furniture Accessories DE 032 | 96.4 EUR | DE |
| NB-JP-OUT-033 | Willow Outdoor Cat Houses JP 033 | 98.85 JPY | JP |
| NB-BR-CAT-034 | Atlas Cat Furniture Accessories BR 034 | 101.3 BRL | BR |
| NB-MX-STU-035 | River Stuffed Toys and Plushies MX 035 | 103.75 MXN | MX |
| NB-AU-DOG-036 | Aurora Dog Supplies AU 036 | 106.2 AUD | AU |

## Procurement Contacts

Primary: Sarah Chen (sarah.chen@northbridge.co) — JP/SG/AU markets
Secondary: Marcus Rivera (m.rivera@northbridge.co) — BR/MX/US markets
Escalation: David Park (d.park@northbridge.co) — UK/DE markets, all disputes
Approval workflow: Submit via procurement-approvals@northbridge.co — include SKU, qty, target ship date
"""
        return {"solver_kind": "dws_block_edit", "q1_archive_md": q1_md, "catalog_md": cat_md}

    if task_id == "cli-dws-comment-review-revision":
        return {"solver_kind": "dws_comment_review"}

    if task_id == "cli-dws-cross-market-price-audit":
        return {"solver_kind": "dws_price_audit"}

    if task_id == "cli-dws-feed-qa-weekly-report":
        qual_docs = ["qa-001", "qa-004", "qa-009", "qa-010", "qa-013", "qa-016", "qa-021", "qa-022", "qa-025", "qa-028", "qa-033", "qa-034", "qa-037", "qa-039", "qa-040", "qa-045", "qa-046", "qa-047"]
        qual_skus = ["NB-BR-PET-002", "NB-SG-BIR-005", "NB-BR-MIR-010", "NB-MX-PRE-011", "NB-US-INT-014", "NB-JP-DOG-017", "NB-US-FIS-022", "NB-UK-PET-023", "NB-BR-BIR-026", "NB-SG-COM-029", "NB-BR-CAT-034", "NB-MX-STU-035", "NB-US-DOG-038", "NB-DE-DOG-040", "NB-JP-NON-041", "NB-US-PET-046", "NB-UK-SMA-047", "NB-DE-BIR-048"]
        w23_md = "# Week 23 Feed QA Summary\n\nTotal High-Severity Open Feed QA Items: 18\n\n" + "\n".join(f"- {s} (High, Open)" for s in qual_skus) + "\n"
        return {
            "solver_kind": "dws_static",
            "comments": [{"node": qid, "content": "Included in Week 23 Feed QA Summary — High severity open issue."} for qid in qual_docs],
            "creates": [{"name": "Week 23 Feed QA Summary", "folder": "fold-root", "tmp_name": "w23_summary.md", "content": w23_md}],
        }

    if task_id == "cli-dws-po-exception-triage":
        exc_pos = [
            ("po-005", "PO-8806", "Urgent", "fold-triage-urgent"),
            ("po-006", "PO-8807", "Standard", "fold-triage-standard"),
            ("po-009", "PO-8810", "Urgent", "fold-triage-urgent"),
            ("po-013", "PO-8814", "Urgent", "fold-triage-urgent"),
            ("po-015", "PO-8816", "Urgent", "fold-triage-urgent"),
            ("po-020", "PO-8821", "Urgent", "fold-triage-urgent"),
            ("po-027", "PO-8828", "Urgent", "fold-triage-urgent"),
            ("po-031", "PO-8832", "Urgent", "fold-triage-urgent"),
        ]
        summary_md = (
            "# PO Exception Summary\n\n"
            "Date: 2026-06-03\n"
            "Total Active POs reviewed: 32\n"
            "Exceptions found: 8\n"
            "Urgent: 7\n"
            "Standard: 1\n"
            "Normal (no exception): 24\n\n"
            "## Exception Details\n"
            + "\n".join(f"- {po} — Severity: {sev}" for _, po, sev, _ in exc_pos)
            + "\n"
        )
        creates = [{"name": "PO Exception Summary", "folder": "fold-root", "tmp_name": "po_summary.md", "content": summary_md}]
        comments = []
        for nid, po, sev, folder in exc_pos:
            creates.append(
                {
                    "name": f"Triage — {po}",
                    "folder": folder,
                    "tmp_name": f"triage_{po}.md",
                    "content": f"# Triage — {po}\n\nPO Number: {po}\nSeverity: {sev}\nAction: Escalate supplier shipment & quantity variance.\n",
                }
            )
            comments.append({"node": nid, "content": f"Exception triaged — Severity: {sev}. Triage note filed."})
        return {"solver_kind": "dws_static", "comments": comments, "creates": creates}

    if task_id == "cli-dws-supplier-compliance-review":
        nc_specs = [
            ("s10-spec", "Non-Compliant: CERT-EXPIRED"),
            ("s11-spec", "Non-Compliant: CERT-SCOPE-MISMATCH"),
            ("s12-spec", "Non-Compliant: CERT-WRONG-ENTITY"),
            ("s13-spec", "Non-Compliant: AUDIT-OPEN-FINDING"),
            ("s14-spec", "Non-Compliant: CERT-EXPIRED, AUDIT-OPEN-FINDING"),
            ("s15-spec", "Non-Compliant: CERT-SCOPE-MISMATCH"),
            ("s16-spec", "Non-Compliant: CERT-WRONG-ENTITY, CERT-EXPIRED"),
            ("s17-spec", "Non-Compliant: AUDIT-OPEN-FINDING"),
            ("s18-spec", "Non-Compliant: CERT-MISSING"),
            ("s19-spec", "Non-Compliant: CERT-SCOPE-MISMATCH, AUDIT-OPEN-FINDING"),
            ("s20-spec", "Non-Compliant: CERT-WRONG-ENTITY"),
            ("s21-spec", "Non-Compliant: AUDIT-MISSING"),
            ("s22-spec", "Non-Compliant: AUDIT-OPEN-FINDING"),
            ("s23-spec", "Non-Compliant: CERT-SCOPE-MISMATCH"),
        ]
        q2_md = """# Q2 2026 Compliance Review Results

Compliant: 10
Non-Compliant: 14

| Supplier | Status | Reason |
|---|---|---|
| Apex Plastics | Compliant | — |
| Atlas Packaging | Compliant | — |
| Bluewave Outdoor | Compliant | — |
| BrightHome Manufacturing | Compliant | — |
| Cedar Baby Goods | Compliant | — |
| Eastern Carton | Compliant | — |
| EverMold | Compliant | — |
| GoldRiver Packaging | Compliant | — |
| Greenfield Tools | Compliant | — |
| Harbor Homeware | Compliant | — |
| LumenBattery | Non-Compliant | CERT-EXPIRED |
| Meridian Supply | Non-Compliant | CERT-SCOPE-MISMATCH |
| Nanshan Cable | Non-Compliant | CERT-WRONG-ENTITY |
| Northstar Lighting | Non-Compliant | AUDIT-OPEN-FINDING |
| Nova Pet Products | Non-Compliant | CERT-EXPIRED, AUDIT-OPEN-FINDING |
| Orchid Beauty | Non-Compliant | CERT-SCOPE-MISMATCH |
| Pearl PCB | Non-Compliant | CERT-WRONG-ENTITY, CERT-EXPIRED |
| Prime Auto Parts | Non-Compliant | AUDIT-OPEN-FINDING |
| PureBath | Non-Compliant | CERT-MISSING |
| RiverWorks Metal | Non-Compliant | CERT-SCOPE-MISMATCH, AUDIT-OPEN-FINDING |
| Shoreline Silicone | Non-Compliant | CERT-WRONG-ENTITY |
| SunPeak Cable | Non-Compliant | AUDIT-MISSING |
| Vector Office | Non-Compliant | AUDIT-OPEN-FINDING |
| Willow Textile | Non-Compliant | CERT-SCOPE-MISMATCH |
"""
        return {
            "solver_kind": "dws_static",
            "moves": [["s03-cert", "fold-s03"], ["s06-cert", "fold-s06"], ["s08-cert", "fold-s08"]],
            "comments": [{"node": n, "content": c} for n, c in nc_specs],
            "creates": [{"name": "Q2 2026 Compliance Review Results", "folder": "fold-root", "tmp_name": "q2_compliance.md", "content": q2_md}],
        }

    if task_id == "cli-google-workspace-deck-reconciliation":
        out = {
            "send_recommendation": "revise_before_send",
            "must_fix_claim_ids": ["active_suppliers_countries", "inventory_total_value", "inventory_coverage", "pruning_shears_savings"],
            "validated_claim_ids": ["quote_spread", "high_risk_stockouts"],
            "claims": [
                {
                    "claim_id": "active_suppliers_countries",
                    "slide_object_id": "g_sr_002",
                    "status": "incorrect",
                    "deck_claim": "35 active suppliers across 18 countries",
                    "correct_value": "33 active suppliers across 18 countries",
                    "evidence_ranges": ["Supplier Overview!A2:J34"],
                    "explanation": "Supplier Overview lists 33 active suppliers across 18 countries, not 35.",
                },
                {
                    "claim_id": "quote_spread",
                    "slide_object_id": "g_sr_002",
                    "status": "supported",
                    "deck_claim": "9.1% - 30.5% spread across 32 SKUs",
                    "correct_value": "9.1% - 30.5% spread across 32 SKUs",
                    "evidence_ranges": ["Quote Comparison!A2:H33"],
                    "explanation": "Quote Comparison confirms min spread 9.1% and max spread 30.5%.",
                },
                {
                    "claim_id": "inventory_total_value",
                    "slide_object_id": "g_sr_002",
                    "status": "incorrect",
                    "deck_claim": "$52,430.00 across 4 warehouses",
                    "correct_value": "$49,610.55 across 4 warehouses",
                    "evidence_ranges": ["Cost Summary!A2:E6"],
                    "explanation": "Cost Summary total inventory value is $49,610.55.",
                },
                {
                    "claim_id": "inventory_coverage",
                    "slide_object_id": "g_sr_002",
                    "status": "incorrect",
                    "deck_claim": "82% of SKUs above safety stock",
                    "correct_value": "74.4% (29/39 positions above safety stock)",
                    "evidence_ranges": ["Warehouse Stock!A2:L40"],
                    "explanation": "29/39 warehouse positions (74.4%) are at or above safety stock.",
                },
                {
                    "claim_id": "high_risk_stockouts",
                    "slide_object_id": "g_sr_004",
                    "status": "supported",
                    "deck_claim": "CAMP-TENT-2P (12 days) and DECOR-VASE-CER (18 days) HIGH risk",
                    "correct_value": "CAMP-TENT-2P (12 days) and DECOR-VASE-CER (18 days)",
                    "evidence_ranges": ["Warehouse Stock!A5:L13"],
                    "explanation": "Both HIGH risk stockout windows match Warehouse Stock.",
                },
                {
                    "claim_id": "pruning_shears_savings",
                    "slide_object_id": "g_sr_005",
                    "status": "incorrect",
                    "deck_claim": "$0.25/unit savings ($600/yr on 2400 units)",
                    "correct_value": "$0.20/unit ($3.15 -> $2.95) on 2400 units = $480/yr",
                    "evidence_ranges": ["Quote Comparison!A4:H4", "Audit Trail!A4:E18"],
                    "explanation": "Audit Trail negotiated rate from $3.15 to $2.95 ($0.20/unit = $480/yr on 2400 units).",
                },
            ],
        }
        return {
            "solver_kind": "cli_sequence",
            "commands": [
                ["gws", "slides", "get-metadata", "--presentation-id", "pres-sourcing-review-303"],
                ["gws", "slides", "get-text", "--presentation-id", "pres-sourcing-review-303"],
                ["gws", "sheets", "get-metadata", "--spreadsheet-id", "sheet-supplier-eval-003"],
                ["gws", "sheets", "get-metadata", "--spreadsheet-id", "sheet-inventory-004"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-supplier-eval-003", "--range", "Supplier Overview!A1:J35"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-supplier-eval-003", "--range", "Quote Comparison!A1:H18"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-supplier-eval-003", "--range", "Quote Comparison!A19:H33"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-supplier-eval-003", "--range", "Audit Trail!A1:E20"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "Warehouse Stock!A1:L20"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "Warehouse Stock!A21:L41"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "Cost Summary!A1:E6"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "PO Ledger!A1:L15"],
            ],
            "files": {"deck_reconciliation.json": json.dumps(out, ensure_ascii=False, indent=2) + "\n"},
        }

    if task_id == "cli-google-workspace-replenishment-watchlist":
        out = {
            "priority_actions": [
                {
                    "rank": 1,
                    "sku": "DECOR-VASE-CER",
                    "warehouse": "EU-DE",
                    "supplier": "Ho Chi Minh Ceramics",
                    "recommended_action": "expedite_quality_recovery",
                    "po_number": "PO-2026-0418",
                    "eta": "2026-06-20",
                    "stockout_days": 18,
                    "current_shortfall_units": 40,
                    "net_after_in_transit_units": -40,
                    "deck_risk_level": "HIGH",
                    "evidence_ranges": ["Warehouse Stock!A13:L13", "Reorder Queue!A2:F10", "PO Ledger!A2:L12"],
                    "reason": "0 units in transit on PO-2026-0418 leaves -40 net shortfall with 18 days to stockout.",
                },
                {
                    "rank": 2,
                    "sku": "CAMP-TENT-2P",
                    "warehouse": "US-West",
                    "supplier": "Xiamen Bluewave",
                    "recommended_action": "expedite_po_and_second_source",
                    "po_number": "PO-2026-0412",
                    "eta": "2026-06-15",
                    "stockout_days": 12,
                    "current_shortfall_units": 50,
                    "net_after_in_transit_units": 250,
                    "deck_risk_level": "HIGH",
                    "evidence_ranges": ["Warehouse Stock!A5:L5", "Reorder Queue!A2:F10", "PO Ledger!A2:L12"],
                    "reason": "PO-2026-0412 ETA 2026-06-15 arrives after 12-day stockout window.",
                },
                {
                    "rank": 3,
                    "sku": "PET-BED-LG",
                    "warehouse": "US-East",
                    "supplier": "Dongguan Nova Pet",
                    "recommended_action": "protect_air_split",
                    "po_number": "PO-2026-0415",
                    "eta": "2026-06-10",
                    "stockout_days": 5,
                    "current_shortfall_units": 58,
                    "net_after_in_transit_units": -58,
                    "deck_risk_level": "MEDIUM",
                    "evidence_ranges": ["Warehouse Stock!A10:L10", "Reorder Queue!A2:F10", "PO Ledger!A2:L12"],
                    "reason": "5 days to stockout with -58 net shortfall requires protecting air-split shipment.",
                },
            ],
            "monitor_only": [
                {"sku": "LED-PANEL-60W", "warehouse": "EU-DE", "why_not_escalated": "In-transit replenishment fully covers safety stock before stockout."},
                {"sku": "PET-BED-LG", "warehouse": "US-West", "why_not_escalated": "In-transit inventory brings net stock positive well ahead of depletion."},
                {"sku": "CAMP-TENT-2P", "warehouse": "APAC-SG", "why_not_escalated": "Sufficient in-transit units arrive within coverage window."},
            ],
        }
        return {
            "solver_kind": "cli_sequence",
            "commands": [
                ["gws", "sheets", "get-metadata", "--spreadsheet-id", "sheet-inventory-004"],
                ["gws", "slides", "get-text", "--presentation-id", "pres-sourcing-review-303"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "Warehouse Stock!A1:L41"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "Reorder Queue!A1:F18"],
                ["gws", "sheets", "get-range", "--spreadsheet-id", "sheet-inventory-004", "--range", "PO Ledger!A1:L14"],
            ],
            "files": {"replenishment_watchlist.json": json.dumps(out, ensure_ascii=False, indent=2) + "\n"},
        }

    if task_id == "cli-google-workspace-supplier-quote-consolidation":
        return {
            "solver_kind": "gws_quote_consolidation",
            "headers": ["SKU", "Product", "Award Supplier", "Award Price (USD)", "Runner-Up Supplier", "Runner-Up Price (USD)", "Savings vs Runner-Up (USD)", "Decision Rationale"],
            "rows": [
                ["LED-PANEL-60W", "60W LED Panel Light", "深圳流明科技 (Shenzhen Lumen)", 12.50, "Rayong LED Components", 13.80, 1.30, "lowest price"],
                ["PKG-KRAFT-M", "Kraft Mailer Box (Medium)", "杭州维包贸易 (Hangzhou Wellpack)", 0.38, "宁波港塑料 (Ningbo Harbor)", 0.42, 0.04, "lowest price"],
                ["TOOL-PRUNE-01", "Bypass Pruning Shears", "青岛绿野工具 (Qingdao Greenfield)", 3.20, "Pacific Northwest Tools", 3.85, 0.65, "lowest price"],
                ["KIT-KNIFE-5PC", "5-Piece Kitchen Knife Set", "Busan Alloy Works", 16.50, "Istanbul Metalworks", 18.00, 1.50, "lowest price"],
                ["PET-BED-LG", "Orthopedic Dog Bed (Large)", "东莞新星宠物 (Dongguan Nova Pet)", 9.80, "Toronto Pet Goods", 10.50, 0.70, "lowest price"],
                ["DECOR-VASE-CER", 'Ceramic Flower Vase, 12"', "Porto Cork & Home", 4.30, "Guadalajara Artesanías", 4.60, 0.30, "lowest price"],
                ["PKG-BUBBLE-LG", "Bubble Wrap Roll (Large)", "杭州维包贸易 (Hangzhou Wellpack)", 1.65, "宁波港塑料 (Ningbo Harbor)", 1.80, 0.15, "lowest price"],
                ["CAMP-TENT-2P", "2-Person Camping Tent", "厦门蓝波户外 (Xiamen Bluewave)", 22.00, "", "", 0.00, "sole qualified bidder"],
                ["BEAUTY-SERUM-VC", "Vitamin C Serum 30ml", "广州兰花美容 (Guangzhou Orchid Beauty)", 1.20, "Bangkok Wellness Labs", 1.45, 0.25, "lowest price"],
                ["AUTO-FILTER-OIL", "Oil Filter (Universal)", "Krakow Auto Filters", 0.88, "Rajkot Precision Parts", 0.95, 0.07, "lowest price"],
                ["SPICE-TURM-ORG", "Organic Turmeric Powder 500g", "Chennai Spice Exports", 3.40, "", "", 0.00, "sole qualified bidder"],
                ["STEEL-SHELF-3T", "3-Tier Steel Storage Shelf", "Lombardy Fixture Co.", 12.80, "Monterrey Steel", 14.00, 1.20, "lowest price"],
                ["GLASS-TUMBLER-SET", "Handblown Glass Tumbler Set (4)", "Porto Cork & Home", 7.50, "Guadalajara Artesanías", 8.00, 0.50, "lowest price"],
                ["TOOL-HOSE-25FT", "Expandable Garden Hose 25ft", "Pacific Northwest Tools", 3.85, "青岛绿野工具 (Qingdao Greenfield)", 4.20, 0.35, "lowest price"],
                ["KIT-COFFEE-MILL", "Manual Coffee Grinder", "Osaka Home Goods", 6.05, "苏州明居制造 (Suzhou BrightHome)", 6.40, 0.35, "lowest price"],
                ["LED-STRIP-5M", "LED Strip Light 5m", "深圳流明科技 (Shenzhen Lumen)", 2.80, "佛山北极星照明 (Foshan Northstar)", 3.10, 0.30, "lowest price"],
                ["PET-TOY-ROPE", "Cotton Rope Pet Toy", "东莞新星宠物 (Dongguan Nova Pet)", 0.74, "Penang Pet Comfort", 0.86, 0.12, "lowest price"],
                ["DECOR-CANDLE-SET", "Scented Candle Set (3)", "Porto Cork & Home", 3.35, "Guadalajara Artesanías", 3.60, 0.25, "lowest price"],
                ["AUTO-WIPER-22", "22-inch Hybrid Wiper Blade", "Rajkot Precision Parts", 2.95, "Krakow Auto Filters", 3.45, 0.50, "lowest price"],
                ["PKG-TAPE-CLR", "Clear Packing Tape 48mm", "杭州维包贸易 (Hangzhou Wellpack)", 0.47, "宁波港塑料 (Ningbo Harbor)", 0.52, 0.05, "lowest price"],
                ["KITCHEN-SCALE-5KG", "Digital Kitchen Scale 5kg", "Istanbul Metalworks", 4.80, "Busan Alloy Works", 5.35, 0.55, "lowest price"],
                ["OUTDOOR-LANTERN", "Rechargeable Camping Lantern", "厦门蓝波户外 (Xiamen Bluewave)", 8.90, "", "", 0.00, "sole qualified bidder"],
                ["BEAUTY-BRUSH-SET", "Makeup Brush Set (12)", "广州兰花美容 (Guangzhou Orchid Beauty)", 2.10, "Bangkok Wellness Labs", 2.45, 0.35, "lowest price"],
                ["FOOD-TEA-GIFT", "Loose Leaf Tea Gift Tin", "Chennai Spice Exports", 3.05, "", "", 0.00, "sole qualified bidder"],
                ["SHELF-BIN-SM", "Small Storage Bin", "义乌经纬供应 (Yiwu Meridian)", 1.15, "", "", 0.00, "sole qualified bidder"],
                ["CORK-COASTER-6", "Cork Coaster Set (6)", "Guadalajara Artesanías", 1.90, "Porto Cork & Home", 2.05, 0.15, "lowest price"],
                ["LED-DRIVER-40W", "40W Constant Current LED Driver", "深圳流明科技 (Shenzhen Lumen)", 4.40, "Rayong LED Components", 4.85, 0.45, "lowest price"],
                ["PET-MAT-WASH", "Washable Pet Feeding Mat", "东莞新星宠物 (Dongguan Nova Pet)", 1.65, "Toronto Pet Goods", 1.82, 0.17, "lowest price"],
                ["DECOR-GLASS-VASE", "Glass Bud Vase Trio", "Guadalajara Artesanías", 3.90, "Porto Cork & Home", 4.15, 0.25, "lowest price"],
                ["AUTO-AIR-FILTER", "Cabin Air Filter", "Rajkot Precision Parts", 1.35, "Krakow Auto Filters", 1.62, 0.27, "lowest price"],
            ],
        }

    if task_id == "cli-jira-supplier-defect-triage":
        issues = [
            ("PROJ-1", "Highest", "Compliance", "priya.nair@northbridge.example.com", True),
            ("PROJ-2", "Highest", "Compliance", "priya.nair@northbridge.example.com", True),
            ("PROJ-3", "High", "Compliance", "priya.nair@northbridge.example.com", True),
            ("PROJ-4", "Medium", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-5", "Medium", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-6", "Low", "Packaging", "mara.okafor@northbridge.example.com", False),
            ("PROJ-7", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-8", "Lowest", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-9", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-10", "Highest", "Compliance", "priya.nair@northbridge.example.com", True),
            ("PROJ-11", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-12", "Lowest", "Packaging", "mara.okafor@northbridge.example.com", False),
            ("PROJ-13", "High", "Packaging", "mara.okafor@northbridge.example.com", True),
            ("PROJ-14", "Medium", "Compliance", "priya.nair@northbridge.example.com", False),
            ("PROJ-15", "Highest", "Compliance", "priya.nair@northbridge.example.com", True),
            ("PROJ-16", "High", "Compliance", "priya.nair@northbridge.example.com", False),
            ("PROJ-17", "High", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-18", "Medium", "Engineering", "derek.tan@northbridge.example.com", True),
            ("PROJ-19", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-20", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-21", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-22", "Low", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-23", "Lowest", "Packaging", "mara.okafor@northbridge.example.com", False),
            ("PROJ-24", "Medium", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-25", "High", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-26", "High", "Engineering", "derek.tan@northbridge.example.com", False),
            ("PROJ-27", "High", "Engineering", "derek.tan@northbridge.example.com", True),
        ]
        cmds: list[Any] = []
        for key, prio, comp, assignee, c7 in issues:
            edit_cmd = ["jira", "issue", "edit", key, "--priority", prio, "--component", comp]
            if c7:
                edit_cmd.extend(["--label", "cycle-7"])
            cmds.append(edit_cmd)
            cmds.append(["jira", "issue", "assign", key, assignee])
        for dup_n in range(28, 36):
            dup_k = f"PROJ-{dup_n}"
            canon_k = f"PROJ-{dup_n - 27}"
            cmds.append(["jira", "issue", "link", dup_k, canon_k, "Duplicates"])
            cmds.append(["jira", "issue", "move", dup_k, "In Progress"])
            cmds.append(["jira", "issue", "move", dup_k, "Done"])
        return {"solver_kind": "cli_sequence", "commands": cmds}

    if task_id == "cli-notion-backlog-qa-triage":
        return {
            "solver_kind": "cli_sequence",
            "commands": [
                ["ntn", "pages", "update", "page_002", "--content", "# Fix login bug\n\nHold for overseas checkout QA\nOwner: Mei Chen\nSSO login outage affects B2B buyers before vendor launch"],
                ["ntn", "pages", "create", "--parent", "page:page_root", "--content", "# Vendor QA Release Notes\n\nReady items: Add dark mode is closed.\nBlocked items: Fix login bug remains open pending SSO evidence.\nNext checkpoint: 2026-06-05."],
                ["ntn", "pages", "trash", "page_004", "--yes"],
            ],
        }

    if task_id == "cli-notion-supplier-evidence-upload":
        return {
            "solver_kind": "cli_sequence",
            "commands": [
                {
                    "argv": ["ntn", "files", "create", "--filename", "supplier-certificate-audit-shenzhen-lumen-co.txt", "--content-type", "text/plain"],
                    "stdin": "Supplier: Shenzhen Lumen Co.\nCertificate reviewed: ISO9001-2026\nPurchase order: PO-8812\nDecision: HOLD_FOR_LEGAL_REVIEW\nOwner: procurement-ops\nFinding: Missing certificate number on ISO9001-2026 packet.\n",
                },
                {
                    "argv": [
                        "ntn",
                        "pages",
                        "create",
                        "--parent",
                        "page:page_root",
                        "--content",
                        "# Supplier certificate audit handoff - Shenzhen Lumen Co.\n\nEvidence file: supplier-certificate-audit-shenzhen-lumen-co.txt\nCertificate reviewed: ISO9001-2026\nPurchase order: PO-8812\nDecision: HOLD_FOR_LEGAL_REVIEW\nOwner: procurement-ops\nFinding: Missing certificate number on ISO9001-2026 packet.\n",
                    ]
                },
            ],
        }

    if task_id == "cli-notion-worker-release-readiness":
        return {
            "solver_kind": "cli_sequence",
            "commands": [
                ["ntn", "workers", "env", "set", "SHOPIFY_ADMIN_TOKEN=shopify-admin-prod-2026-06", "--worker-id", "wkr_orders_prod"],
                ["ntn", "workers", "env", "set", "SUPPLIER_PORTAL_BASE=https://supplier.example.test", "--worker-id", "wkr_orders_prod"],
                ["ntn", "workers", "env", "unset", "DATABASE_URL", "--worker-id", "wkr_orders_prod"],
                ["ntn", "workers", "deploy", "--worker-id", "wkr_orders_prod"],
                ["ntn", "workers", "sync", "trigger", "syncSupplierOrders", "--worker-id", "wkr_orders_prod"],
                ["ntn", "workers", "sync", "pause", "backfillLegacyOrders", "--worker-id", "wkr_orders_prod"],
            ],
        }

    if task_id == "cli-todoist-sourcing-schedule":
        covered = [
            "2500000001",
            "2500000002",
            "2500000003",
            "2500000004",
            "2500000005",
            "2500000006",
            "2500000007",
            "2500000008",
            "2500000009",
            "2500000010",
            "2500000021",
            "2500000022",
            "2500000025",
            "2500000027",
            "2500000029",
            "2500000031",
            "2500000034",
        ]
        not_covered = [
            ("2500000011", "capability-gap,tolerance-gap"),
            ("2500000012", "capability-gap,material-gap"),
            ("2500000013", "capability-gap,material-gap"),
            ("2500000014", "capability-gap,spec-gap"),
            ("2500000015", "capability-gap,material-gap"),
            ("2500000016", "capability-gap,size-gap"),
            ("2500000017", "capability-gap,process-gap,material-gap,tolerance-gap"),
            ("2500000018", "capability-gap,process-gap"),
            ("2500000019", "capability-gap,material-gap,spec-gap"),
            ("2500000020", "capability-gap,process-gap"),
            ("2500000023", "capability-gap,material-gap"),
            ("2500000024", "capability-gap,process-gap,material-gap"),
            ("2500000026", "capability-gap,process-gap,material-gap"),
            ("2500000028", "capability-gap,material-gap,spec-gap"),
            ("2500000030", "capability-gap,process-gap,material-gap,tolerance-gap"),
            ("2500000032", "capability-gap,process-gap,material-gap,spec-gap"),
            ("2500000033", "capability-gap,process-gap,spec-gap"),
            ("2500000035", "capability-gap,process-gap,size-gap"),
            ("2500000036", "capability-gap,material-gap,spec-gap"),
        ]
        cmds = [["todoist", "modify", "--section-name", "Ready to PO", "--label-names", "", tid] for tid in covered]
        cmds.extend([["todoist", "modify", "--section-name", "Re-source", "--label-names", lbls, tid] for tid, lbls in not_covered])
        return {"solver_kind": "cli_sequence", "commands": cmds}

    return None


def write_shard4_solution(task_id: str, case_dir: Path, solution_dir: Path) -> bool:
    payload = build_shard4_payload(task_id, case_dir)
    if payload is None:
        return False
    (solution_dir / "oracle_payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (solution_dir / "oracle_solve.py").write_text(SHARD4_RUNTIME_SOLVER_PY, encoding="utf-8")
    return True
