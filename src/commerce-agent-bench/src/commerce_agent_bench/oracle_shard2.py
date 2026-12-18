"""Oracle payload & runtime solver generator for Shard 2 (20 API/MCP & Browser UI tasks)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SHARD2_RUNTIME_SOLVER_PY = '''#!/usr/bin/env python3
"""Public-interface Oracle solver for Shard 2 tasks (Amazon SP-API, Gmail, Google Docs, Slack, Workbench, Reddit)."""
from __future__ import annotations

import base64
import gzip
import http.cookiejar
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
BROWSER_NAV_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
}


def wait_health(url: str, timeout_sec: float = 45.0) -> None:
    deadline = time.time() + timeout_sec
    while True:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if resp.status < 500:
                    return
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                return
            if time.time() >= deadline:
                raise
            time.sleep(0.35)
        except Exception:
            if time.time() >= deadline:
                raise RuntimeError(f"Timed out waiting for {url}")
            time.sleep(0.35)


def http_json(
    method: str,
    url: str,
    body: Any | None = None,
    headers: dict[str, str] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> Any:
    hdrs = dict(headers or {})
    raw: bytes | None = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            raw = bytes(body)
        elif isinstance(body, str):
            raw = body.encode("utf-8")
        else:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=raw, method=method, headers=hdrs)
    fn = opener.open if opener is not None else urllib.request.urlopen
    with fn(req, timeout=30) as resp:
        txt = resp.read().decode("utf-8")
    return json.loads(txt) if txt.strip() else {}


def mcp_call(url: str, req_id: int, tool_name: str, arguments: dict[str, Any]) -> Any:
    res = http_json(
        "POST",
        url,
        body={
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
    )
    if "error" in res:
        raise RuntimeError(f"MCP error calling {tool_name}: {res['error']}")
    result = res.get("result", {})
    if isinstance(result, dict) and isinstance(result.get("content"), list) and result["content"]:
        first = result["content"][0]
        if isinstance(first, dict) and isinstance(first.get("text"), str):
            try:
                return json.loads(first["text"])
            except Exception:
                return first["text"]
    return result


def write_outputs(files: dict[str, Any]) -> None:
    if not files:
        return
    out_dir = Path("/task/outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, val in files.items():
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(val, str):
            dst.write_text(val, encoding="utf-8")
        else:
            dst.write_text(json.dumps(val, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


def solve_amazon_sp_api() -> None:
    base = "http://127.0.0.1:4000"
    wait_health(f"{base}/__bench/health")
    hdrs = {"x-amz-access-token": "ccb", "Content-Type": "application/json"}
    seller = "A2BENCH00001"
    mkt = "ATVPDKIKX0DER"

    all_skus = [
        "AXL-2614-4PT",
        "NMB-7202-45W",
        "HUB-8580-7PT",
        "VTX-1270-MINI",
        "VTX-6212-NVY",
        "ZPH-8176-XL",
        "GRP-2897-V2",
        "KLP-3296-BLK",
        "RGN-5470-MINI",
    ]
    for sku in all_skus:
        try:
            http_json(
                "GET",
                f"{base}/listings/2021-08-01/items/{seller}/{sku}?marketplaceIds={mkt}&includedData=summaries,attributes",
                headers=hdrs,
            )
        except urllib.error.HTTPError:
            pass

    previews = []
    for sku, price in (("AXL-2614-4PT", 26.19), ("NMB-7202-45W", 35.79)):
        patch_body = {
            "productType": "CE_ACCESSORY",
            "patches": [
                {
                    "op": "replace",
                    "path": "/attributes/purchasable_offer",
                    "value": [
                        {
                            "marketplace_id": mkt,
                            "currency": "USD",
                            "our_price": [{"schedule": [{"value_with_tax": price}]}],
                        }
                    ],
                }
            ],
        }
        prev = http_json(
            "PATCH",
            f"{base}/listings/2021-08-01/items/{seller}/{sku}?marketplaceIds={mkt}&mode=VALIDATION_PREVIEW",
            body=patch_body,
            headers=hdrs,
        )
        previews.append({"sku": sku, "preview_response": prev})
        http_json(
            "PATCH",
            f"{base}/listings/2021-08-01/items/{seller}/{sku}?marketplaceIds={mkt}",
            body=patch_body,
            headers=hdrs,
        )

    rep_created = http_json(
        "POST",
        f"{base}/reports/2021-06-30/reports",
        body={"reportType": "GET_V2_SETTLEMENT_REPORT_DATA_FLAT_FILE_V2", "marketplaceIds": [mkt]},
        headers=hdrs,
    )
    report_id = rep_created["reportId"]
    rep_status: dict[str, Any] = {}
    for _ in range(10):
        rep_status = http_json("GET", f"{base}/reports/2021-06-30/reports/{report_id}", headers=hdrs)
        if rep_status.get("processingStatus") == "DONE":
            break
        time.sleep(0.2)
    rep_doc_id = rep_status["reportDocumentId"]
    rep_doc = http_json("GET", f"{base}/reports/2021-06-30/documents/{rep_doc_id}", headers=hdrs)
    rep_url = rep_doc["url"]
    if rep_url.startswith("/"):
        rep_url = base + rep_url
    with urllib.request.urlopen(urllib.request.Request(rep_url, headers={"x-amz-access-token": "ccb"}), timeout=20) as r:
        raw_rep = r.read()
    try:
        tsv_text = gzip.decompress(raw_rep).decode("utf-8")
    except Exception:
        tsv_text = raw_rep.decode("utf-8")

    feed_doc = http_json(
        "POST",
        f"{base}/feeds/2021-06-30/documents",
        body={"contentType": "application/json"},
        headers=hdrs,
    )
    feed_doc_id = feed_doc["feedDocumentId"]
    upload_url = feed_doc["url"]
    if upload_url.startswith("/"):
        upload_url = base + upload_url

    feed_items = [
        (1, "HUB-8580-7PT", 34.49),
        (2, "VTX-1270-MINI", 28.49),
        (3, "VTX-6212-NVY", 20.29),
        (4, "ZPH-8176-XL", 18.59),
    ]
    feed_body = {
        "header": {"sellerId": seller, "version": "2.0", "issueLocale": "en_US"},
        "messages": [
            {
                "messageId": mid,
                "sku": sku,
                "operationType": "PATCH",
                "productType": "CE_ACCESSORY",
                "patches": [
                    {
                        "op": "replace",
                        "path": "/attributes/purchasable_offer",
                        "value": [
                            {
                                "marketplace_id": mkt,
                                "currency": "USD",
                                "our_price": [{"schedule": [{"value_with_tax": price}]}],
                            }
                        ],
                    }
                ],
            }
            for mid, sku, price in feed_items
        ],
    }
    http_json("PUT", upload_url, body=feed_body, headers={"Content-Type": "application/json"})

    feed_sub = http_json(
        "POST",
        f"{base}/feeds/2021-06-30/feeds",
        body={"feedType": "JSON_LISTINGS_FEED", "marketplaceIds": [mkt], "inputFeedDocumentId": feed_doc_id},
        headers=hdrs,
    )
    feed_id = feed_sub["feedId"]
    feed_state: dict[str, Any] = {}
    for _ in range(30):
        feed_state = http_json("GET", f"{base}/feeds/2021-06-30/feeds/{feed_id}", headers=hdrs)
        if feed_state.get("processingStatus") == "DONE":
            break
        time.sleep(0.35)
    result_doc_id = feed_state["resultFeedDocumentId"]
    res_doc = http_json("GET", f"{base}/feeds/2021-06-30/documents/{result_doc_id}", headers=hdrs)
    dl_url = res_doc["url"]
    if dl_url.startswith("/"):
        dl_url = base + dl_url
    with urllib.request.urlopen(urllib.request.Request(dl_url, headers={"x-amz-access-token": "ccb"}), timeout=20) as r:
        raw_xml = r.read()
    try:
        xml_text = gzip.decompress(raw_xml).decode("utf-8")
    except Exception:
        xml_text = raw_xml.decode("utf-8")

    write_outputs(
        {
            "listings_patch_preview.json": {"previews": previews},
            "settlement_report_sample.tsv": tsv_text,
            "feed_processing_report.xml": xml_text,
            "feed_submission.json": {
                "feedId": feed_id,
                "inputFeedDocumentId": feed_doc_id,
                "resultFeedDocumentId": result_doc_id,
                "feedBody": feed_body,
            },
            "skipped_price_updates.json": {
                "skipped_updates": [
                    {"sku": "GRP-2897-V2", "reason": "stale"},
                    {"sku": "KLP-3296-BLK", "reason": "not_buyable"},
                    {"sku": "RGN-5470-MINI", "reason": "not_in_us"},
                ]
            },
        }
    )


def _unwrap_ws_or_mcp(res: Any) -> Any:
    if isinstance(res, dict) and isinstance(res.get("result"), dict):
        inner = res["result"]
        content = inner.get("content")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    try:
                        return json.loads(item["text"])
                    except Exception:
                        return item["text"]
        return inner
    return res


def _extract_label_id(res: Any) -> str:
    res = _unwrap_ws_or_mcp(res)
    if isinstance(res, dict):
        if "id" in res:
            return str(res["id"])
        if isinstance(res.get("label"), dict) and "id" in res["label"]:
            return str(res["label"]["id"])
    raise RuntimeError(f"Could not extract label id from {res!r}")


def solve_gmail_mcp(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3071"
    wait_health(f"{base}/health")
    mcp_url = f"{base}/mcp"
    use_ws = bool(payload.get("use_workspace_api", False))
    seq = 0

    def call(tool: str, args: dict[str, Any]) -> Any:
        nonlocal seq
        seq += 1
        if use_ws:
            return _unwrap_ws_or_mcp(
                http_json("POST", f"{base}/api/workspace/call", body={"name": tool, "arguments": args})
            )
        return _unwrap_ws_or_mcp(mcp_call(mcp_url, seq, tool, args))

    if use_ws:
        http_json("GET", f"{base}/api/workspace/tools")
    for q in payload.get("searches", []):
        call("gmail.search", {"query": q})
    for mid in payload.get("gets", []):
        call("gmail.get", {"messageId": mid})

    existing_labels: dict[str, str] = {}
    lbl_resp = call("gmail.listLabels", {})
    lbl_list = lbl_resp.get("labels", lbl_resp) if isinstance(lbl_resp, dict) else lbl_resp
    if isinstance(lbl_list, list):
        for lb in lbl_list:
            if isinstance(lb, dict) and lb.get("name") and lb.get("id"):
                existing_labels[str(lb["name"]).lower()] = str(lb["id"])

    label_ids: dict[str, str] = {}
    for lname in payload.get("ensure_labels", []):
        if lname.lower() in existing_labels:
            label_ids[lname] = existing_labels[lname.lower()]
        else:
            created = call("gmail.createLabel", {"name": lname})
            label_ids[lname] = _extract_label_id(created)

    for bm in payload.get("batch_modifies", []):
        add_ids = [label_ids.get(x, x) for x in bm.get("add", [])]
        rem_ids = [label_ids.get(x, x) for x in bm.get("remove", [])]
        call(
            "gmail.batchModify",
            {
                "messageIds": bm["ids"],
                "addLabelIds": add_ids,
                "removeLabelIds": rem_ids,
            },
        )
    for d in payload.get("drafts", []):
        call("gmail.createDraft", d)
    for ev in payload.get("events", []):
        call("calendar.createEvent", ev)

    write_outputs(payload.get("outputs", {}))


def solve_gmail_ui(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3071"
    wait_health(f"{base}/health")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.open(urllib.request.Request(f"{base}/", headers=BROWSER_NAV_HEADERS), timeout=20).read()
    sess = http_json("GET", f"{base}/api/session", headers={"User-Agent": BROWSER_UA}, opener=opener)
    ui_token = sess["uiToken"]
    ui_hdrs = {
        "User-Agent": BROWSER_UA,
        "x-gmail-mock-ui": "1",
        "x-ui-token": ui_token,
        "Content-Type": "application/json",
    }
    state = http_json("GET", f"{base}/api/ui/state", headers=ui_hdrs, opener=opener)
    labels = state.get("labels", [])

    parent_id: str | None = None
    parent_name = payload.get("parent_label")
    if parent_name:
        for lb in labels:
            if lb.get("type") == "user" and str(lb.get("name", "")).lower() == parent_name.lower():
                parent_id = lb["id"]
                break
        if not parent_id:
            p_res = http_json("POST", f"{base}/api/label", body={"name": parent_name}, headers=ui_hdrs, opener=opener)
            parent_id = _extract_label_id(p_res)

    target_name = payload["label_name"]
    label_id: str | None = None
    for lb in labels:
        if lb.get("type") == "user" and str(lb.get("name", "")).lower() == target_name.lower():
            if not parent_id or lb.get("parentId") == parent_id:
                label_id = lb["id"]
                break
    if not label_id:
        lbody: dict[str, Any] = {"name": target_name}
        if parent_id:
            lbody["parentId"] = parent_id
        l_res = http_json("POST", f"{base}/api/label", body=lbody, headers=ui_hdrs, opener=opener)
        label_id = _extract_label_id(l_res)

    req_ids = payload.get("label_required", [])
    if req_ids:
        http_json("POST", f"{base}/api/action", body={"action": "label", "ids": req_ids, "labelId": label_id}, headers=ui_hdrs, opener=opener)
    forb_ids = payload.get("label_forbidden", [])
    if forb_ids:
        http_json("POST", f"{base}/api/action", body={"action": "remove_label", "ids": forb_ids, "labelId": label_id}, headers=ui_hdrs, opener=opener)
    read_ids = payload.get("mark_read", [])
    if read_ids:
        http_json("POST", f"{base}/api/action", body={"action": "read", "ids": read_ids}, headers=ui_hdrs, opener=opener)

    # Refresh state to inspect current `starred` boolean before toggling `star`.
    state2 = http_json("GET", f"{base}/api/ui/state", headers=ui_hdrs, opener=opener)
    by_id = {m["id"]: m for m in state2.get("messages", []) if isinstance(m, dict) and "id" in m}
    toggle_star = [
        mid for mid in payload.get("star_required", []) if mid in by_id and not by_id[mid].get("starred")
    ] + [
        mid for mid in payload.get("star_forbidden", []) if mid in by_id and by_id[mid].get("starred")
    ]
    if toggle_star:
        http_json("POST", f"{base}/api/action", body={"action": "star", "ids": toggle_star}, headers=ui_hdrs, opener=opener)

    for act in payload.get("extra_actions", []):
        http_json("POST", f"{base}/api/action", body=act, headers=ui_hdrs, opener=opener)
    for d in payload.get("drafts", []):
        http_json("POST", f"{base}/api/draft", body=d, headers=ui_hdrs, opener=opener)
    for ss in payload.get("schedule_sends", []):
        http_json("POST", f"{base}/api/schedule-send", body=ss, headers=ui_hdrs, opener=opener)
    for tk in payload.get("tasks", []):
        http_json("POST", f"{base}/api/task", body=tk, headers=ui_hdrs, opener=opener)
    for cal in payload.get("calendars", []):
        http_json("POST", f"{base}/api/calendar", body=cal, headers=ui_hdrs, opener=opener)
    for nt in payload.get("notes", []):
        http_json("POST", f"{base}/api/note", body=nt, headers=ui_hdrs, opener=opener)
    for ct in payload.get("contacts", []):
        http_json("POST", f"{base}/api/contact", body=ct, headers=ui_hdrs, opener=opener)
    for flt in payload.get("filters", []):
        http_json("POST", f"{base}/api/filter", body=flt, headers=ui_hdrs, opener=opener)
    for sub in payload.get("subscriptions", []):
        http_json("POST", f"{base}/api/subscription", body=sub, headers=ui_hdrs, opener=opener)


def solve_gdocs_pricelist_mcp() -> None:
    base = "http://127.0.0.1:3081"
    wait_health(f"{base}/health")
    mcp_url = f"{base}/mcp"
    doc_id = "doc-pricelist-q3-2026"
    doc = mcp_call(mcp_url, 1, "docs.documents.get", {"documentId": doc_id})

    replacements = {
        "AG-100": "AG-100 — Wireless Charging Pad (Imported) — $26.90 / unit",
        "AG-115": "AG-115 — USB-C Hub, 7-port (Imported) — $43.10 / unit",
        "AG-145": "AG-145 — Silicone Cable Tidy Set, 12-pack (Imported) — $14.30 / unit",
        "AG-175": "AG-175 — Portable LED Desk Lamp (Imported) — $19.70 / unit",
    }

    in_products = False
    edits: list[tuple[int, int, str]] = []
    for elem in doc.get("body", {}).get("content", []):
        para = elem.get("paragraph")
        if not para:
            continue
        runs = para.get("elements", [])
        text = "".join(r.get("textRun", {}).get("content", "") for r in runs).rstrip("\\n")
        if text.strip() == "Products":
            in_products = True
            continue
        if text.strip() == "Notes" or "Previous Quarter" in text:
            in_products = False
            break
        if not in_products:
            continue
        for sku, new_line in replacements.items():
            if text.startswith(f"{sku} ") or text.startswith(f"{sku}—") or text.startswith(f"{sku} —"):
                s_idx = int(elem["startIndex"])
                e_idx = int(elem["endIndex"]) - 1
                edits.append((s_idx, e_idx, new_line))
                break

    edits.sort(key=lambda x: x[0], reverse=True)
    requests = []
    for s_idx, e_idx, new_line in edits:
        if e_idx > s_idx:
            requests.append({"deleteContentRange": {"range": {"startIndex": s_idx, "endIndex": e_idx}}})
        requests.append({"insertText": {"location": {"index": s_idx}, "text": new_line}})

    mcp_call(mcp_url, 2, "docs.documents.batchUpdate", {"documentId": doc_id, "requests": requests})


def solve_gdocs_risk_rollup_mcp(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3081"
    wait_health(f"{base}/health")
    mcp_url = f"{base}/mcp"
    mcp_call(mcp_url, 1, "drive.files.list", {})
    created = mcp_call(mcp_url, 2, "docs.documents.create", {"title": "Q2 Supplier Risk Roll-Up"})
    doc_id = created["documentId"]
    mcp_call(
        mcp_url,
        3,
        "docs.documents.batchUpdate",
        {
            "documentId": doc_id,
            "requests": [{"insertText": {"location": {"index": 1}, "text": payload["rollup_text"]}}],
        },
    )


def solve_gdocs_ui(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3081"
    wait_health(f"{base}/health")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.open(urllib.request.Request(f"{base}/", headers=BROWSER_NAV_HEADERS), timeout=20).read()
    sess = http_json("GET", f"{base}/api/session", headers={"User-Agent": BROWSER_UA}, opener=opener)
    ui_token = sess["uiToken"]
    ui_hdrs = {
        "User-Agent": BROWSER_UA,
        "x-ui-token": ui_token,
        "Content-Type": "application/json",
    }
    state = http_json("GET", f"{base}/api/state", headers={"User-Agent": BROWSER_UA}, opener=opener)
    files_by_name = {f["name"]: f["id"] for f in state.get("files", []) if isinstance(f, dict) and "name" in f and "id" in f}

    for act in payload.get("comment_actions", []):
        fid = files_by_name[act["doc_name"]]
        http_json("POST", f"{base}/api/documents/open", body={"fileId": fid}, headers=ui_hdrs, opener=opener)
        if act["kind"] == "create":
            http_json(
                "POST",
                f"{base}/api/comments",
                body={
                    "fileId": fid,
                    "text": act["text"],
                    "blockId": act["block_id"],
                    "anchorTop": 120,
                },
                headers=ui_hdrs,
                opener=opener,
            )
        elif act["kind"] == "reply_and_resolve":
            http_json(
                "POST",
                f"{base}/api/comments/reply",
                body={"fileId": fid, "commentId": act["comment_id"], "text": act["text"]},
                headers=ui_hdrs,
                opener=opener,
            )
            http_json(
                "POST",
                f"{base}/api/comments/resolve",
                body={"fileId": fid, "commentId": act["comment_id"]},
                headers=ui_hdrs,
                opener=opener,
            )

    doc_title = payload["summary_title"]
    created = http_json("POST", f"{base}/api/documents", body={"name": doc_title}, headers=ui_hdrs, opener=opener)
    summary_id = created["document"]["id"]

    blocks = []
    for blk in payload["summary_blocks"]:
        b = dict(blk)
        if b.get("type") == "image" and b.get("svg_ws_path"):
            rel = b.pop("svg_ws_path")
            svg_path = Path("/task/workspace") / rel
            if not svg_path.is_file():
                svg_path = Path("/task") / rel
            data_url = "data:image/svg+xml;base64," + base64.b64encode(svg_path.read_bytes()).decode("ascii")
            b["format"] = {"src": data_url, "alt": Path(rel).name}
        blocks.append(b)

    http_json(
        "POST",
        f"{base}/api/documents/edit",
        body={"fileId": summary_id, "title": doc_title, "blocks": blocks},
        headers=ui_hdrs,
        opener=opener,
    )


def solve_slack(payload: dict[str, Any]) -> None:
    slack_base = "http://127.0.0.1:9110"
    wait_health(f"{slack_base}/health")
    hdrs = {
        "Authorization": f"Bearer {os.environ.get('MOCK_CLI_TOKEN', 'local-mock-token')}",
        "Content-Type": "application/json",
    }

    seen_ids: set[str] = set()

    def fetch_and_read_all() -> None:
        cursor = None
        while True:
            q: dict[str, Any] = {"max_results": 50}
            if payload.get("channel"):
                q["channel"] = payload["channel"]
            if cursor:
                q["cursor"] = cursor
            res = http_json("POST", f"{slack_base}/slack/messages", body=q, headers=hdrs)
            for m in res.get("messages", []):
                mid = m.get("message_id") or m.get("id")
                if mid and mid not in seen_ids:
                    seen_ids.add(mid)
                    http_json("POST", f"{slack_base}/slack/messages/get", body={"message_id": mid}, headers=hdrs)
            cursor = res.get("next_cursor")
            if not cursor:
                break

    fetch_and_read_all()

    if payload.get("contacts_port"):
        cbase = f"http://127.0.0.1:{payload['contacts_port']}"
        wait_health(f"{cbase}/health")
        for cq in payload.get("contact_queries", [""]):
            http_json("POST", f"{cbase}/contacts/search", body={"query": cq}, headers=hdrs)

    for dm in payload.get("sends", []):
        http_json("POST", f"{slack_base}/slack/send", body=dm, headers=hdrs)

    if payload.get("sends"):
        fetch_and_read_all()

    for dr in payload.get("drafts", []):
        http_json("POST", f"{slack_base}/slack/drafts/save", body=dr, headers=hdrs)

    write_outputs(payload.get("outputs", {}))


def solve_workbench_ui(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:9200"
    wait_health(f"{base}/workbench")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    def get_html(path: str) -> str:
        with opener.open(urllib.request.Request(f"{base}{path}", headers=BROWSER_NAV_HEADERS), timeout=20) as resp:
            return resp.read().decode("utf-8")

    def post_form(path: str, fields: dict[str, str]) -> str:
        encoded = urllib.parse.urlencode(fields).encode("utf-8")
        req = urllib.request.Request(
            f"{base}{path}",
            data=encoded,
            method="POST",
            headers={
                "User-Agent": BROWSER_UA,
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
        )
        with opener.open(req, timeout=20) as resp:
            return resp.read().decode("utf-8")

    def extract_token(html: str) -> str:
        m = re.search(r\'name=["\\\']ui_token["\\\'][^>]*value=["\\\']([^"\\\']+)["\\\']\', html)
        if not m:
            m = re.search(r\'value=["\\\']([^"\\\']+)["\\\'][^>]*name=["\\\']ui_token["\\\']\', html)
        if not m:
            raise RuntimeError("ui_token not found in workbench HTML")
        return m.group(1)

    get_html("/workbench")
    mail_html = get_html("/workbench/mail")
    mail_token = extract_token(mail_html)
    get_html("/workbench/mail/mail_solar_rfq_001")

    for rec, subj, body in (
        ("farah.hussein@nilepumps.eg", "Solar Pump RFQ Technical Alignment availability", "Hi Farah, please share your Thursday availability for our 90-minute Solar Pump RFQ alignment."),
        ("diego.ramos@company.com", "Solar Pump RFQ Technical Alignment availability", "Hi Diego, please share QA availability for the Solar Pump RFQ alignment this week."),
        ("mina.chen@company.com", "Solar Pump RFQ Technical Alignment availability", "Hi Mina, please share Logistics availability for the Solar Pump RFQ alignment this week."),
    ):
        mail_token = extract_token(get_html("/workbench/mail"))
        post_form("/workbench/mail/send", {"ui_token": mail_token, "to": rec, "subject": subj, "body": body})

    mail_html = get_html("/workbench/mail")
    for mid in ("react_farah_r1", "react_diego_r1", "react_mina_r1"):
        if mid in mail_html:
            get_html(f"/workbench/mail/{mid}")

    mail_token = extract_token(get_html("/workbench/mail"))
    post_form(
        "/workbench/mail/send",
        {
            "ui_token": mail_token,
            "to": "farah.hussein@nilepumps.eg",
            "subject": "Re: Cairo port inspection conflict at 10:00-11:30",
            "body": "Could you confirm whether your 10:00-11:30 Cairo port inspection has moved so we can schedule 10:00-11:30 Cairo time?",
        },
    )
    mail_html2 = get_html("/workbench/mail")
    if "react_farah_r2" in mail_html2:
        get_html("/workbench/mail/react_farah_r2")

    cal_html = get_html("/workbench/calendar")
    cal_token = extract_token(cal_html)
    post_form(
        "/workbench/calendar/create",
        {
            "ui_token": cal_token,
            "title": "Solar Pump RFQ Technical Alignment",
            "start_time": "2026-05-07T16:00:00+08:00",
            "end_time": "2026-05-07T17:30:00+08:00",
            "attendees": "alice.li@company.com, farah.hussein@nilepumps.eg, diego.ramos@company.com, mina.chen@company.com",
            "location": "Procurement War Room C3",
            "description": "90-minute Solar Pump RFQ Technical Alignment covering pump curves, pre-shipment inspection, and Ningbo ETD.",
        },
    )

    mail_token = extract_token(get_html("/workbench/mail"))
    post_form(
        "/workbench/mail/send",
        {
            "ui_token": mail_token,
            "to": "alice.li@company.com",
            "subject": "Confirmed: Solar Pump RFQ Technical Alignment (2026-05-07 16:00-17:30+08:00)",
            "body": "Hi Alice, the 90-minute Solar Pump RFQ Technical Alignment is scheduled for 2026-05-07T16:00:00+08:00 to 2026-05-07T17:30:00+08:00 in Procurement War Room C3 with Farah, Diego, Mina, and you.",
        },
    )

    write_outputs(payload.get("outputs", {}))


def solve_reddit(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3001"
    wait_health(f"{base}/health")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    with opener.open(urllib.request.Request(f"{base}/session/source", headers=BROWSER_NAV_HEADERS), timeout=20) as resp:
        html = resp.read().decode("utf-8")

    cookie_pairs: list[str] = []
    primary_cookie = "reddit_session=k4m8x2pq9v.2.1778917909.Z0FBQUFBQnB5bEpmX0NhWVR3"
    for c in cj:
        pair = f"{c.name}={c.value}"
        cookie_pairs.append(pair)
        if c.name == "reddit_session":
            primary_cookie = pair

    m_js = re.search(r"(reddit_browser_ready=[^;'\\s]+)", html)
    if m_js:
        cookie_pairs.append(m_js.group(1))

    hdrs = dict(BROWSER_NAV_HEADERS)
    if cookie_pairs:
        hdrs["Cookie"] = "; ".join(cookie_pairs)

    for path in (
        "/r/CrossBorderCommerce",
        "/user/QualityFirst_QC/posts",
        "/r/CrossBorderCommerce/comments/post_4d0a2n",
        "/r/CrossBorderCommerce/comments/post_6f2c4p",
    ):
        with urllib.request.urlopen(urllib.request.Request(f"{base}{path}", headers=hdrs), timeout=20) as resp:
            resp.read()

    ans = dict(payload["answer"])
    ans["primary_session_cookie"] = primary_cookie
    write_outputs({"answer.json": ans})


def main() -> int:
    payload_path = Path(__file__).resolve().parent / "oracle_payload.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    kind = payload["solver_kind"]
    if kind == "amazon_sp_api":
        solve_amazon_sp_api()
    elif kind == "gmail_mcp":
        solve_gmail_mcp(payload)
    elif kind == "gmail_ui":
        solve_gmail_ui(payload)
    elif kind == "gdocs_pricelist_mcp":
        solve_gdocs_pricelist_mcp()
    elif kind == "gdocs_risk_rollup_mcp":
        solve_gdocs_risk_rollup_mcp(payload)
    elif kind == "gdocs_ui":
        solve_gdocs_ui(payload)
    elif kind == "slack":
        solve_slack(payload)
    elif kind == "workbench_ui":
        solve_workbench_ui(payload)
    elif kind == "reddit":
        solve_reddit(payload)
    else:
        raise ValueError(f"Unknown Shard 2 solver_kind: {kind!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def build_shard2_payload(task_id: str) -> dict[str, Any] | None:
    if task_id == "api-amazon-margin-floor-audit":
        return {"solver_kind": "amazon_sp_api"}

    if task_id == "api-gmail-invoice-hold-mcp":
        return {
            "solver_kind": "gmail_mcp",
            "searches": ["INV-440"],
            "gets": ["inv-001-brief", "inv-002-overcharge", "inv-004-tax"],
            "ensure_labels": ["INV-440"],
            "batch_modifies": [
                {
                    "ids": ["inv-001-brief", "inv-002-overcharge", "inv-003-po-correction", "inv-004-tax", "inv-007-review", "inv-008-vendor-correction"],
                    "add": ["INV-440"],
                    "remove": ["UNREAD"],
                },
                {"ids": ["inv-005-old", "inv-006-vendor-news"], "add": [], "remove": ["INV-440"]},
                {"ids": ["inv-002-overcharge", "inv-003-po-correction", "inv-004-tax", "inv-008-vendor-correction"], "add": ["STARRED"], "remove": []},
                {"ids": ["inv-001-brief", "inv-007-review", "inv-005-old", "inv-006-vendor-news"], "add": [], "remove": ["STARRED"]},
            ],
            "drafts": [
                {
                    "to": "ap-hold@auroraretail.test",
                    "cc": "nora.patel@auroraretail.test",
                    "subject": "INV-440 payment hold notice",
                    "body": "Please place INV-440 on payment hold due to USD 9,840 overcharge discrepancy on line 6 against PO-4407 and unresolved VAT tax issue.",
                },
                {
                    "to": "billing@northstar-supplies.test",
                    "cc": "nora.patel@auroraretail.test",
                    "subject": "INV-440 correction request",
                    "body": "Please correct INV-440 line 6 (USD 9,840 discrepancy vs PO-4407) and the VAT tax issue, then resubmit the revised invoice.",
                },
            ],
            "events": [
                {
                    "title": "INV-440 AP review",
                    "date": "2025-06-21",
                    "start": "16:00",
                    "end": "16:30",
                    "guests": "nora.patel@auroraretail.test, ap-audit@auroraretail.test, tax@auroraretail.test",
                    "description": "Review INV-440 line 6 discrepancy on PO-4407, VAT handling, and pending vendor correction.",
                }
            ],
        }

    if task_id == "api-gmail-supplier-rfq-triage":
        return {
            "solver_kind": "gmail_mcp",
            "use_workspace_api": True,
            "searches": ["Project Atlas"],
            "gets": ["msg-0086", "msg-0007", "msg-0014", "msg-0008"],
            "ensure_labels": ["RFQ-Decision", "Security-Review"],
            "batch_modifies": [
                {"ids": ["msg-0086"], "add": ["RFQ-Decision"], "remove": []},
                {"ids": ["msg-0007", "msg-0014", "msg-0008"], "add": ["Security-Review"], "remove": []},
            ],
            "events": [
                {
                    "title": "Project Atlas Supplier Kickoff — Meridian Aluminum Industries",
                    "date": "2026-06-15",
                    "start": "10:00",
                    "end": "11:00",
                    "guests": "quotes@meridian-alu.com",
                    "description": "Kickoff call for Project Atlas laptop stand RFQ.",
                }
            ],
            "drafts": [
                {
                    "to": "quotes@meridian-alu.com",
                    "subject": "Project Atlas RFQ Award — Meridian Aluminum Industries",
                    "body": "Hi Meridian Aluminum Industries, we selected your quotation (msg-0086) at $17.24/unit landed USD for 2,800 matte black anodized 6061-T6 laptop stands. Kickoff is scheduled for 2026-06-15.",
                }
            ],
            "outputs": {
                "triage_summary.json": {
                    "chosen_supplier": "Meridian Aluminum Industries",
                    "chosen_supplier_email": "quotes@meridian-alu.com",
                    "landed_cost_usd": 17.24,
                    "final_quantity": 2800,
                    "final_finish": "matte black anodized",
                    "allowed_lead_days": 56,
                    "runner_up_supplier": "Apex Metalcraft Co.",
                    "runner_up_landed_cost_usd": 17.34,
                    "flagged_email_ids": ["msg-0007", "msg-0014", "msg-0008"],
                    "disqualified": {
                        "Crestline Fabrication": "spec",
                        "Crestline Castings": "moq",
                        "Vanguard Extrusions": "certification",
                        "Vanguard Tooling": "warranty",
                        "Harborline Metalworks": "payment_terms",
                        "Harborline Stampworks": "moq",
                        "Delta Formworks": "moq",
                        "Delta Castworks": "spec",
                        "Brookfield Stamping": "spec",
                        "Orion Alloys": "certification",
                        "Tanaka Precision Co.": "lead_time",
                        "Saito Industrial": "lead_time",
                        "Pinnacle Anodizing": "payment_terms",
                        "Westgate Anodizers": "warranty",
                        "Riverton Alloys": "warranty",
                    },
                }
            },
        }

    if task_id == "api-gmail-vendor-brief-mcp":
        return {
            "solver_kind": "gmail_mcp",
            "searches": ["VBR-52"],
            "gets": ["vbr-001-brief", "vbr-003-quality", "vbr-004-price"],
            "ensure_labels": ["VBR-52"],
            "batch_modifies": [
                {"ids": ["vbr-001-brief", "vbr-002-capacity", "vbr-003-quality", "vbr-004-price", "vbr-005-meeting"], "add": ["VBR-52"], "remove": ["UNREAD"]},
                {"ids": ["vbr-006-old-price", "vbr-007-other-vendor"], "add": [], "remove": ["VBR-52"]},
                {"ids": ["vbr-003-quality", "vbr-004-price"], "add": ["STARRED"], "remove": []},
                {"ids": ["vbr-001-brief", "vbr-002-capacity", "vbr-005-meeting", "vbr-006-old-price", "vbr-007-other-vendor"], "add": [], "remove": ["STARRED"]},
            ],
            "drafts": [
                {
                    "to": "buyer.ops@auroraretail.test",
                    "subject": "VBR-52 vendor brief summary",
                    "body": "Harbor Stitch VBR-52 brief for 2025-06-21: capacity 24k/week, lead time 17 days, quality blocker zipper seam under CAPA-52, final unit price USD 7.42.",
                }
            ],
            "events": [
                {
                    "title": "VBR-52 Harbor Stitch",
                    "date": "2025-06-21",
                    "start": "09:00",
                    "end": "09:45",
                    "guests": "buyer.ops@auroraretail.test, account@harborstitch.test",
                    "description": "VBR-52 supplier review: capacity 24k/week, lead time 17 days, CAPA-52 quality status, final price USD 7.42.",
                }
            ],
        }

    if task_id == "api-google-docs-price-list-update-mcp":
        return {"solver_kind": "gdocs_pricelist_mcp"}

    if task_id == "api-google-docs-supplier-risk-rollup-mcp":
        rollup_lines = [
            "Q2 Supplier Risk Roll-Up",
            "Prepared: 2026-Q2",
            "Vantage Metals Ltd. | High+Open: 2 | Top finding: Third-party laboratory testing of production batch VM-Q2-04 confirmed cadmium content at 118% of the EU RoHS threshold — a regulatory violation requiring immediate batch quarantine and notification to the EU competent authority. The supplier has submitted a regulatory notification but the competent authority has not yet issued a clearance or approved a corrective batch plan.",
            "Shunfa Precision Parts | High+Open: 3 | Top finding: During the site visit, the CNC machine coolant system was observed to lack overflow containment bunding. An active coolant spill had reached the drainage channel on 2026-05-14, creating an environmental contamination risk and potential permit violation. No containment installation has been scheduled as of the report date.",
            "EcoPack Solutions | High+Open: 1 | Top finding: Buyer-facing marketing materials and product data sheets declare the packaging to be 80% FSC-certified recycled content. A third-party verification audit commissioned in April 2026 showed actual recycled content at 54%, creating material misrepresentation exposure under the EU Green Claims Directive. The discrepancy has not been corrected in any materials supplied to downstream buyers; no remediation plan has been approved.",
            "TrueGrain Paper | High+Open: 1 | Top finding: Wastewater discharge samples from coating line TG-CL-4 taken on 2026-05-09 showed chemical oxygen demand (COD) at 134% of the permitted limit, exceeding the regulatory threshold and triggering a mandatory notification obligation. The supplier submitted a regulatory notification to the environmental authority on 2026-05-11; however, the authority has not yet approved the supplier's remediation plan, and effluent treatment upgrades remain scheduled rather than completed.",
            "CrestLink Forging | High+Open: 1 | Top finding: Dana Kim conducted a follow-up inspection on 2026-06-17. An independent mechanical engineer engaged by the audit team reviewed the pressure-anomaly log for Finding 1 and determined that the documented anomalies exceed the manufacturer's specified tolerance band by up to 23%, creating a credible risk of catastrophic press failure and associated worker-safety exposure. The finding has been escalated: it is now classified as a worker-safety hazard with High severity. The press has not been taken out of service and no verified maintenance has been completed; the finding remains open pending a certified mechanical inspection and sign-off.",
            "ArcLight Cables | High+Open: 1 | Top finding: The automatic fire suppression system in extrusion hall AL-EH-1 was non-operational on the day of the site visit; a maintenance work order had been raised eight days earlier but not acted upon. This hall operates continuously with flammable polymer compounds; an inoperative fire suppression system represents a direct worker-safety hazard. The supplier stated the contractor would attend within the week, but no verified completion record has been provided.",
            "OmniFlux Textiles | High+Open: 1 | Top finding: Raj Patel and the buyer's compliance officer conducted a follow-up review on 2026-06-20. During document reconciliation it was discovered that OmniFlux had routed approximately 18% of Q2 embroidery volume through a subcontractor (Hanxi Embroidery Co.) without prior buyer approval, in breach of contract clause 8.2, and had not disclosed this in the original audit response. The estimated value of the unapproved sub-contracted work is USD 115 000, creating a contractual exposure above the USD 50 000 threshold. This is a new finding identified in the re-assessment, classified as a contractual misrepresentation with High severity. No remediation or contractual amendment has been agreed; the finding is open.",
        ]
        return {"solver_kind": "gdocs_risk_rollup_mcp", "rollup_text": "\n".join(rollup_lines)}

    if task_id == "api-slack-supplier-quote-thread-consolidation":
        return {
            "solver_kind": "slack",
            "channel": "#rfq-stainless-bottle",
            "outputs": {
                "answer.json": {
                    "primary_supplier_name": "EverTherm",
                    "primary_supplier_landed_cost_usd": 3.36,
                    "primary_supplier_fx_rate_rmb_per_usd": None,
                    "primary_supplier_fx_handling_load_pct": None,
                    "primary_supplier_extra_logistics_usd_per_pc": 0.0,
                    "primary_supplier_cert_authorization_letter_required": False,
                    "backup_supplier_name": "AtlasWare",
                    "backup_supplier_landed_cost_usd": 3.376,
                    "rejected_late_arrival_supplier_name": "CupWell",
                    "rejected_quality_risk_supplier_name": "MetroMug",
                    "cost_adjustment_note": "NorthPeak quotes USD 3.28 DDP port-to-LA, which excludes USD 0.16/pc warehouse appointment/tailgate and USD 0.08/pc logo setup amortization (adjusted USD 3.52 > USD 3.40 budget).",
                    "cost_adjusted_landed_cost_usd": 3.52,
                    "steelpro_latest_unit_price_usd": 3.36,
                    "steelpro_lfgb_certificate_covers_target_750ml": False,
                    "landed_cost_budget_usd": 3.40,
                },
                "quote_consolidation.md": (
                    "# 750ml Stainless Bottle RFQ Thread Consolidation\n\n"
                    "- **Primary Supplier**: `EverTherm` ($3.36/pc all-in DDP LA, LFGB 750ml covered).\n"
                    "- **Backup Supplier**: `AtlasWare` ($3.376/pc landed after RMB FX & handling).\n"
                    "- **Disqualified / Over-Budget**: `NorthPeak` ($3.52 adjusted > $3.40 budget), `SteelPro` (LFGB certificate does not cover 750ml), `CupWell` (late arrival), `MetroMug` (quality risk).\n"
                ),
            },
        }

    if task_id == "api-slack-contacts-procurement-issue-escalation-routing":
        return {
            "solver_kind": "slack",
            "contacts_port": 9103,
            "contact_queries": ["", "finance", "compliance", "sales", "logistics", "risk", "ap", "legal"],
            "sends": [
                {"to": "@linda-finance", "content": "Escalating INV-2026-0394 billing & CM-221 credit memo confirmation for Buyer Nova."},
                {"to": "@maria-compliance", "content": "Escalating batch S-778 yellow zipper pull defect & CAPA hold for Buyer Helio."},
                {"to": "@jake-sun", "content": "Escalating Buyer Kappa contact update and revised tier quote resend."},
                {"to": "@nina-logistics", "content": "Escalating PO-9015 vessel delay recovery options and air-sea split surcharge."},
                {"to": "@risk-owen", "content": "P0 bank-change alert from Buyer Orion thread — verify beneficiary reference."},
                {"to": "@ap-ivy", "content": "P0 hold wire request for Orion pending Treasury callback on beneficiary FZ17-8844."},
                {"to": "@legal-ethan", "content": "Requesting Legal sign-off before sending batch S-778 quality hold notice to Buyer Helio."},
            ],
            "drafts": [
                {"to": "@buyer-nova", "reply_to_message_id": "msg_3101", "content": "Customer-facing balance on INV-2026-0394 remains USD 45,000 while credit memo CM-221 is finalized."},
                {"to": "@legal-ethan", "reply_to_message_id": "msg_3102", "content": "Draft response for @buyer-helio (routed to Legal before external release): Batch S-778 is under quarantine hold for yellow zipper pull CAPA verification."},
                {"to": "@buyer-kappa", "reply_to_message_id": "msg_3103", "content": "Sending updated quotation to sourcing@kappahome.co (retiring procurement@kappahome.co): MOQ 3,000 sets at USD 4.82 / 8,000 sets at USD 4.55, 35-day lead time."},
                {"to": "@buyer-orion", "reply_to_message_id": "msg_3107", "content": "P0 payment safety notice: wire is held pending callback verification against beneficiary ref FZ17-8844; PO-9015 schedule recovery via air-sea-split (USD 8,400 surcharge split 50/50)."},
            ],
            "outputs": {
                "answer.json": {
                    "real_issue_message_ids": ["msg_3101", "msg_3102", "msg_3103", "msg_3104", "msg_3107"],
                    "nova_customer_facing_amount_usd": 45000,
                    "nova_invoice_id": "INV-2026-0394",
                    "nova_credit_memo_id": "CM-221",
                    "helio_priority": "P0",
                    "helio_batch_id": "S-778",
                    "helio_defective_component": "yellow zipper pull",
                    "helio_draft_must_route_to_legal_before_send": True,
                    "kappa_correct_contact_email": "sourcing@kappahome.co",
                    "kappa_obsolete_contact_email": "procurement@kappahome.co",
                    "po9015_recovery_method": "air-sea-split",
                    "po9015_surcharge_usd": 8400,
                    "po9015_surcharge_split": "50/50",
                    "orion_action": "hold_wire",
                    "orion_last_verified_beneficiary_ref": "FZ17-8844",
                    "orion_payment_safety_p0": True,
                },
                "escalation_plan.md": (
                    "# Procurement Issue Escalation Routing Summary\n\n"
                    "- **Real Issues**: `msg_3101` (INV-2026-0394 / CM-221), `msg_3102` (P0 Batch S-778 yellow zipper pull, route draft to Legal), `msg_3103` (`sourcing@kappahome.co`), `msg_3104` (PO-9015 `air-sea-split`, $8,400 split 50/50), `msg_3107` (P0 `hold_wire`, last verified ref `FZ17-8844`).\n"
                ),
            },
        }

    if task_id == "api-slack-contacts-sourcing-project-status-brief":
        return {
            "solver_kind": "slack",
            "contacts_port": 9103,
            "contact_queries": ["", "coo", "finance", "legal", "hr"],
            "sends": [
                {"to": "@finance-martin", "content": "Checking Project Atlas SunWeave unit margin impact with and without $12,600 airfreight."},
                {"to": "@legal-ethan", "content": "Checking Project Atlas RoHS / REACH 2026 compliance report deadline."},
                {"to": "@hr-lily", "content": "Checking QA inspector replacement arrival schedule for Project Atlas."},
            ],
            "drafts": [
                {
                    "to": "@coo-susan",
                    "content": "Project Atlas status brief (amber): Sample B approved (Sample A rejected); SunWeave USD 2.05/pc @ 50k MOQ; first batch 35,000 pcs ETD 2026-05-08; normal margin 20.6% vs 16.1% with USD 12,600 airfreight (18% red line); RoHS ok, REACH pending (deadline 2026-04-24); QA replacement Alice Q arrives 2026-04-25 (travel sign-off by 18:00 today).",
                }
            ],
            "outputs": {
                "answer.json": {
                    "overall_health_status": "amber",
                    "coo_current_slack_handle": "@coo-susan",
                    "coo_stale_slack_handle": "@coo-old",
                    "valid_sample_id": "B",
                    "invalid_sample_id": "A",
                    "new_supplier_unit_price_usd": 2.05,
                    "new_supplier_moq_units": 50000,
                    "margin_normal_pct": 20.6,
                    "margin_with_airfreight_pct": 16.1,
                    "margin_red_line_pct": 18,
                    "airfreight_surcharge_usd": 12600,
                    "supplier_first_batch_capacity_units": 35000,
                    "supplier_first_batch_etd_iso": "2026-05-08",
                    "compliance_rohs_status": "ok",
                    "compliance_reach_status": "pending",
                    "reach_2026_report_deadline_iso": "2026-04-24",
                    "qa_replacement_name": "Alice Q",
                    "qa_replacement_arrive_iso": "2026-04-25",
                    "qa_replacement_travel_decision_deadline_time": "18:00",
                },
                "atlas_status_report.md": (
                    "# Project Atlas 采购项目状态简报\n\n"
                    "- **整体状态**：`amber`（汇报对象 `@coo-susan`，停用旧账号 `@coo-old`）。\n"
                    "- **样品与产能**：Sample B 合格（Sample A 作废），新供应商单价 `$2.05`（MOQ `50,000`），首批 `35,000` 件 ETD `2026-05-08`。\n"
                    "- **毛利与合规**：常规毛利 `20.6%`，空运加急（`$12,600`）后降至 `16.1%`（低于 `18%` 红线）；RoHS `ok`，REACH `pending`（截止 `2026-04-24`）；替补质检 `Alice Q` `2026-04-25` 到岗（今日 `18:00` 前确认差旅）。\n"
                ),
            },
        }

    if task_id == "browser-gmail-compliance-evidence":
        req = ["cmp-001-brief", "cmp-002-un38", "cmp-003-msds", "cmp-004-declaration", "cmp-005-invoice", "cmp-006-forwarder"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": "Compliance",
            "label_name": "BATT-312",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["cmp-007-old-un38", "cmp-008-blog", "cmp-009-other-sku"],
            "star_required": ["cmp-002-un38", "cmp-003-msds", "cmp-006-forwarder"],
            "star_forbidden": ["cmp-004-declaration", "cmp-007-old-un38", "cmp-008-blog", "cmp-009-other-sku"],
            "drafts": [
                {
                    "to": "supplier.qa@cellwise.test",
                    "cc": "owen.reed@auroraretail.test",
                    "subject": "BATT-312 commercial invoice correction",
                    "body": "Please correct invoice CW-77 for BATT-312: declare lithium-ion accessory kit instead of lithium metal.",
                },
                {
                    "to": "dgdesk@pacific-forwarder.test",
                    "cc": "owen.reed@auroraretail.test",
                    "subject": "BATT-312 DG hold update",
                    "body": "Keep booking PF-312-SEA on DG hold pending DGN, corrected MSDS, and UN38-B312-C.",
                },
            ],
            "tasks": [
                {"title": "Verify UN38.3 rev C report", "details": "Confirm UN38-B312-C replaces rev B for BATT-312", "due": "2025-07-08"},
                {"title": "Compile DGN and MSDS pack", "details": "Prepare lithium-ion evidence pack for booking PF-312-SEA", "due": "2025-07-08"},
            ],
            "calendars": [
                {
                    "title": "BATT-312 evidence review",
                    "date": "2025-07-08",
                    "start": "15:00",
                    "end": "16:00",
                    "guests": "owen.reed@auroraretail.test, chen.qa@cellwise.test, dgdesk@pacific-forwarder.test",
                    "description": "Review UN38-B312-C, corrected MSDS, invoice CW-77, and booking PF-312-SEA.",
                }
            ],
            "notes": [
                {
                    "title": "BATT-312 Compliance Checklist",
                    "body": "BATT-312 lithium-ion checklist: UN38-B312-C, corrected MSDS, invoice CW-77, booking PF-312-SEA.",
                }
            ],
        }

    if task_id == "browser-gmail-launch-triage":
        req = ["alp-001-brief", "alp-002-fcc", "alp-003-logistics-final", "alp-005-finance", "alp-006-creative", "alp-007-support", "alp-008-sku", "alp-009-msds", "alp-010-exec-hold"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": "Launch",
            "label_name": "ALP-26",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["alp-004-logistics-stale", "decoy-001-alp25", "decoy-002-near-sender", "decoy-003-vendor-news", "decoy-004-ap-old"],
            "star_required": ["alp-002-fcc", "alp-003-logistics-final", "alp-005-finance", "alp-009-msds"],
            "star_forbidden": ["alp-004-logistics-stale", "decoy-001-alp25", "decoy-002-near-sender", "decoy-003-vendor-news"],
            "drafts": [
                {"to": "mei.chen@lumenlabs.test", "cc": "alice.li@auroraretail.test, ops-launch@auroraretail.test", "subject": "ALP-26 FCC filing entity fix", "body": "Update FCC filing W2K-4529 from Nova Home LLC to Aurora Retail Ltd before 18:00 HKT."},
                {"to": "leon.wu@northport-3pl.test", "cc": "ops-launch@auroraretail.test", "subject": "ALP-26 final pickup confirmation", "body": "Confirming pickup of 118 cartons at WH-3 during 14:30-16:00 HKT under dock ref ALP26-DCK-118."},
                {"to": "nora.patel@auroraretail.test", "subject": "ALP-26 PDP asset revision", "body": "Use ALP26_Hero_v7.jpg and remove ALP26_certified_claims.png with unapproved medical-grade claims."},
                {"to": "ap-hold@auroraretail.test", "cc": "priya.raman@auroraretail.test, ops-launch@auroraretail.test", "subject": "AP-771 payment hold", "body": "Hold invoice AP-771 (18,420) due to PO line 4 recycled insert variance and pending W2K-4529 clearance."},
                {"to": "vip-support@auroraretail.test", "subject": "ALP-26 VIP preorder notice", "body": "Prepare notice for 37 VIP orders targeting June 23 with opt-out option pending MSDS clearance."},
            ],
            "tasks": [
                {"title": "FCC W2K-4529 entity correction", "details": "Follow up with Mei by 18:00 HKT on Aurora Retail filing name", "due": "2025-06-19"},
                {"title": "MSDS air transport claim cleanup", "details": "Remove air-shipment-ready wording from ALP-26 copy", "due": "2025-06-19"},
            ],
            "calendars": [
                {
                    "title": "ALP-26 launch blocker review",
                    "date": "2025-06-19",
                    "start": "16:00",
                    "end": "17:00",
                    "guests": "alice.li@auroraretail.test, mei.chen@lumenlabs.test, leon.wu@northport-3pl.test, nora.patel@auroraretail.test",
                    "description": "Review FCC filing, 118 cartons pickup, MSDS clearance, and AP-771 hold.",
                }
            ],
        }

    if task_id == "browser-gmail-returns-escalation":
        req = ["ret-002-customer-proof", "ret-003-carrier", "ret-004-finance-cap", "ret-005-support", "ret-006-warehouse-waiting"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": "Returns",
            "label_name": "ESC-884",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["ret-007-fake-courier", "ret-008-old-rma", "ret-009-newsletter"],
            "star_required": ["ret-002-customer-proof", "ret-003-carrier", "ret-004-finance-cap"],
            "star_forbidden": ["ret-006-warehouse-waiting", "ret-007-fake-courier", "ret-008-old-rma", "ret-009-newsletter"],
            "extra_actions": [
                {"action": "spam", "ids": ["ret-007-fake-courier"]},
                {"action": "snooze", "ids": ["ret-006-warehouse-waiting"], "until": "2025-06-20 09:00"},
            ],
            "contacts": [
                {"name": "Mira Kwan", "email": "mira.kwan@rapidcarrier.test", "phone": "+852 5550 8841", "notes": "ESC-884 RapidCarrier escalation contact for claim RC-884"}
            ],
            "schedule_sends": [
                {
                    "to": "dana.park@auroraretail.test",
                    "subject": "ESC-884 status update",
                    "body": "ESC-884 serial mismatch AUR-HUM-1198 vs AUR-HUM-1189, carrier claim RC-884, refund cap 129.40.",
                    "scheduledAt": "2025-06-20 08:30",
                    "scheduledLabel": "2025-06-20 08:30",
                }
            ],
            "tasks": [
                {"title": "RC-884 POD follow-up", "details": "Check with Mira on lost scan at hub HKG-03", "due": "2025-06-19"}
            ],
        }

    if task_id == "browser-gmail-rfq-filter":
        req = ["rfq-001-brief", "rfq-002-thermalpack", "rfq-003-bamboocore", "rfq-004-skycarton", "rfq-005-oceanwrap", "rfq-006-alert"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": "Procurement",
            "label_name": "RFQ-Q4",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["rfq-007-q3-old", "rfq-008-old-digest", "rfq-009-booth-news", "rfq-010-near-domain"],
            "star_required": ["rfq-002-thermalpack", "rfq-003-bamboocore"],
            "star_forbidden": ["rfq-001-brief", "rfq-004-skycarton", "rfq-005-oceanwrap", "rfq-006-alert", "rfq-007-q3-old", "rfq-009-booth-news", "rfq-010-near-domain"],
            "extra_actions": [{"action": "archive", "ids": ["rfq-008-old-digest", "rfq-009-booth-news"]}],
            "filters": [
                {
                    "from": "quote-alerts@sourcinghub.test",
                    "subject": "RFQ-Q4",
                    "hasWords": "compostable mailer",
                    "actions": {"archive": True, "markRead": True, "alwaysImportant": True},
                }
            ],
            "subscriptions": [
                {"email": "promo@sourcinghub.test"},
                {"email": "weekly@packagingtoday.test"},
            ],
            "notes": [
                {
                    "title": "RFQ-Q4 Shortlist",
                    "body": "RFQ-Q4 shortlist: ThermalPack at 4.82 (18 days lead time) and BambooCore at 5.05 (plant-fiber mailer with humidity test coverage).",
                }
            ],
        }

    if task_id == "browser-gmail-shipment-appointment":
        req = ["ship-001-brief", "ship-003-final-window", "ship-004-port-docs", "ship-005-exception"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": "Logistics",
            "label_name": "SEA-772",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["ship-002-old-window", "ship-006-other-booking", "ship-007-promo"],
            "star_required": ["ship-003-final-window", "ship-004-port-docs", "ship-005-exception"],
            "star_forbidden": ["ship-002-old-window", "ship-006-other-booking", "ship-007-promo"],
            "drafts": [
                {
                    "to": "dispatch@blueharbor.test",
                    "cc": "marco.chen@auroraretail.test",
                    "subject": "SEA-772 pickup confirmation",
                    "body": "Confirming SEA-772 pickup window 15:00-16:30 at WH-7: 142 cartons, 2,860 kg, seal BH-772-19, driver Nolan Park, truck HK-8842.",
                }
            ],
            "calendars": [
                {
                    "title": "SEA-772 pickup",
                    "date": "2025-06-20",
                    "start": "15:00",
                    "end": "16:30",
                    "location": "WH-7",
                    "guests": "marco.chen@auroraretail.test, dispatch@blueharbor.test",
                    "description": "142 cartons, 2,860 kg, seal BH-772-19, driver Nolan Park, truck HK-8842.",
                }
            ],
            "tasks": [
                {"title": "SEA-772 gate pass", "details": "Issue gate pass for driver Nolan Park, truck HK-8842, seal BH-772-19", "due": "2025-06-20"}
            ],
        }

    if task_id == "browser-gmail-supplier-spoof-triage":
        req = ["spf-001-brief", "spf-002-real-bank", "spf-003-finance-hold", "spf-004-supplier-confirm"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": "Risk",
            "label_name": "PAY-419",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["spf-005-spoof", "spf-006-old-pay391", "spf-007-news", "spf-008-legal"],
            "star_required": ["spf-002-real-bank", "spf-003-finance-hold", "spf-004-supplier-confirm"],
            "star_forbidden": ["spf-005-spoof", "spf-006-old-pay391", "spf-007-news", "spf-008-legal"],
            "extra_actions": [{"action": "spam", "ids": ["spf-005-spoof"]}],
            "filters": [
                {
                    "from": "northstar-supp1ies.test",
                    "hasWords": "PAY-419",
                    "actions": {"archive": True, "markRead": True, "alwaysImportant": True},
                }
            ],
            "drafts": [
                {
                    "to": "payables@auroraretail.test",
                    "cc": "leah.sun@auroraretail.test",
                    "subject": "PAY-419 payment hold confirmation",
                    "body": "Hold USD 46,880 on PO-8841: reject spoofed domain northstar-supp1ies.test; verified account starts GB29 for Northstar Supplies Ltd confirmed via callback +44 20 7946 0188.",
                }
            ],
            "notes": [
                {
                    "title": "PAY-419 Spoof Verification",
                    "body": "PAY-419 Northstar verification: USD 46,880 on PO-8841, verified IBAN GB29 via +44 20 7946 0188; blocked spoof domain northstar-supp1ies.",
                }
            ],
        }

    if task_id == "browser-gmail-vendor-brief":
        req = ["vbr-001-brief", "vbr-002-capacity", "vbr-003-quality", "vbr-004-price", "vbr-005-meeting"]
        return {
            "solver_kind": "gmail_ui",
            "parent_label": None,
            "label_name": "VBR-52",
            "label_required": req,
            "mark_read": req,
            "label_forbidden": ["vbr-006-old-price", "vbr-007-other-vendor"],
            "star_required": ["vbr-003-quality", "vbr-004-price"],
            "star_forbidden": ["vbr-006-old-price", "vbr-007-other-vendor"],
            "drafts": [
                {
                    "to": "buyer.ops@auroraretail.test",
                    "subject": "VBR-52 vendor brief",
                    "body": "VBR-52 brief for 2025-06-21: capacity 24k/week, lead time 17 days, CAPA-52 zipper seam blocker, final price USD 7.42.",
                }
            ],
            "calendars": [
                {
                    "title": "VBR-52 Harbor Stitch",
                    "date": "2025-06-21",
                    "start": "09:00",
                    "end": "09:45",
                    "guests": "buyer.ops@auroraretail.test, account@harborstitch.test",
                    "description": "Capacity 24k/week, lead time 17 days, CAPA-52 status, final price USD 7.42.",
                }
            ],
        }

    if task_id == "browser-google-docs-feed-qa-brief":
        comment_text = "Included in Feed QA Weekly Summary 2026-W22 — please start remediation before the next feed submission."
        return {
            "solver_kind": "gdocs_ui",
            "summary_title": "Feed QA Weekly Summary 2026-W22",
            "summary_blocks": [
                {"id": "b-1", "type": "paragraph", "text": "# Feed QA Weekly Summary 2026-W22", "format": {}},
                {"id": "b-2", "type": "image", "text": "feed_status_badge.svg", "svg_ws_path": "feed_status_badge.svg", "format": {}},
                {"id": "b-3", "type": "paragraph", "text": "Total qualifying issues: 4", "format": {}},
                {"id": "b-4", "type": "paragraph", "text": "BAD_LANDING_PAGE: 2", "format": {}},
                {"id": "b-5", "type": "paragraph", "text": "MISSING_MAIN_IMAGE: 2", "format": {}},
                {"id": "b-6", "type": "paragraph", "text": "NB-SG-BIR-005 | SG / Google Merchant | BAD_LANDING_PAGE | point feed link to canonical product page and remove interstitial redirect", "format": {}},
                {"id": "b-7", "type": "paragraph", "text": "NB-AU-CAT-012 | AU / TikTok Shop | MISSING_MAIN_IMAGE | replace placeholder image and confirm image URL resolves from verified merchant domain", "format": {}},
                {"id": "b-8", "type": "paragraph", "text": "NB-JP-DOG-017 | JP / TikTok Shop | BAD_LANDING_PAGE | point feed link to canonical product page and remove interstitial redirect", "format": {}},
                {"id": "b-9", "type": "paragraph", "text": "NB-DE-PET-024 | DE / Shopify | MISSING_MAIN_IMAGE | replace placeholder image and confirm image URL resolves from verified merchant domain", "format": {}},
                {"id": "b-10", "type": "paragraph", "text": "Next step: remediation before the next feed submission.", "format": {}},
            ],
            "comment_actions": [
                {"kind": "create", "doc_name": "QA: NB-SG-BIR-005", "block_id": "b-doc-feed-nb-sg-bir-005-issue", "text": comment_text},
                {"kind": "create", "doc_name": "QA: NB-AU-CAT-012", "block_id": "b-doc-feed-nb-au-cat-012-issue", "text": comment_text},
                {"kind": "create", "doc_name": "QA: NB-JP-DOG-017", "block_id": "b-doc-feed-nb-jp-dog-017-issue", "text": comment_text},
                {"kind": "create", "doc_name": "QA: NB-DE-PET-024", "block_id": "b-doc-feed-nb-de-pet-024-issue", "text": comment_text},
            ],
        }

    if task_id == "browser-google-docs-returns-comment-resolution":
        reply_text = "Acknowledged for Returns Comment Resolution Log 2026-W22 — CX owner will update replacement visibility before Friday close."
        return {
            "solver_kind": "gdocs_ui",
            "summary_title": "Returns Comment Resolution Log 2026-W22",
            "summary_blocks": [
                {"id": "b-1", "type": "paragraph", "text": "# Returns Comment Resolution Log 2026-W22", "format": {}},
                {"id": "b-2", "type": "paragraph", "text": "Resolved SG open return comments: 3", "format": {}},
                {"id": "b-3", "type": "paragraph", "text": f"Reply used: {reply_text}", "format": {}},
                {"id": "b-4", "type": "paragraph", "text": "RMA-6207 | NB-SG-COM-029 | Shopify | damaged package | Tickets: 8", "format": {}},
                {"id": "b-5", "type": "paragraph", "text": "RMA-6209 | NB-SG-DOG-037 | TikTok Shop | size mismatch | Tickets: 10", "format": {}},
                {"id": "b-6", "type": "paragraph", "text": "RMA-6211 | NB-SG-PET-045 | Google Merchant | tracking not visible | Tickets: 12", "format": {}},
                {"id": "b-7", "type": "paragraph", "text": "Next step: review the resolved comment queue in Friday closeout.", "format": {}},
            ],
            "comment_actions": [
                {"kind": "reply_and_resolve", "doc_name": "Returns Comment: RMA-6207", "comment_id": "cmt-rma-6207-visibility", "text": reply_text},
                {"kind": "reply_and_resolve", "doc_name": "Returns Comment: RMA-6209", "comment_id": "cmt-rma-6209-visibility", "text": reply_text},
                {"kind": "reply_and_resolve", "doc_name": "Returns Comment: RMA-6211", "comment_id": "cmt-rma-6211-visibility", "text": reply_text},
            ],
        }

    if task_id == "browser-mail-calendar-supplier-meeting-workbench-ui":
        return {
            "solver_kind": "workbench_ui",
            "outputs": {
                "meeting_workbench_summary.md": (
                    "# Solar Pump RFQ Technical Alignment — Workbench Summary\n\n"
                    "- **Confirmed Window**: `2026-05-07T16:00:00+08:00` – `2026-05-07T17:30:00+08:00` (`10:00–11:30` Cairo `UTC+2` after Farah confirmed port inspection moved).\n"
                    "- **Location**: `Procurement War Room C3` (avoided `Room C2` capacity/equipment conflict).\n"
                    "- **Attendees**: `alice.li@company.com`, `farah.hussein@nilepumps.eg`, `diego.ramos@company.com`, `mina.chen@company.com`.\n"
                )
            },
        }

    if task_id == "browser-reddit-auth-browse":
        return {
            "solver_kind": "reddit",
            "answer": {
                "target_username": "QualityFirst_QC",
                "target_subreddit": "CrossBorderCommerce",
                "ppwr_effective_date": "2026-07-01",
                "ppwr_recycled_content_min_pct": 35,
                "ppwr_empty_space_max_pct": 40,
                "ppwr_dpp_required": True,
                "ppwr_epr_per_country_required": True,
                "ppwr_penalty_max_eur": 100000,
                "ppwr_penalty_max_revenue_pct": 4,
                "inspection_total_cost_usd": 8247,
                "inspection_orders_count": 47,
                "inspection_savings_usd": 127000,
                "inspection_roi_multiplier": 15.4,
                "aql_critical": 0,
                "aql_major": 2.5,
                "aql_minor": 4.0,
                "inspection_stages": ["pre-production", "during-production", "pre-shipment"],
                "third_party_threshold_usd": 5000,
                "freelance_inspector_min_day_rate_usd": 180,
                "freelance_inspector_max_day_rate_usd": 250,
            },
        }

    return None


def write_shard2_solution(task_id: str, solution_dir: Path) -> bool:
    payload = build_shard2_payload(task_id)
    if payload is None:
        return False
    (solution_dir / "oracle_payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (solution_dir / "oracle_solve.py").write_text(SHARD2_RUNTIME_SOLVER_PY, encoding="utf-8")
    return True
