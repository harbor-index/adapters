"""Oracle payload & runtime solver generator for Shard 5 (22 tasks: 8 cli/stripe + 14 cli/xfer)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SHARD5_RUNTIME_SOLVER_PY = '''#!/usr/bin/env python3
"""Public-interface Oracle solver for Shard 5 tasks (Stripe CLI & Cross-System CLI Xfer)."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET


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


def run_json(argv: list[str], stdin_text: str | None = None) -> Any:
    proc = run_cli(argv, stdin_text=stdin_text, check=True)
    txt = proc.stdout.strip()
    return json.loads(txt) if txt else {}


def write_tmp(name: str, content: str) -> str:
    p = Path("/tmp") / name
    p.write_text(content, encoding="utf-8")
    os.chmod(p, 0o644)
    return str(p)


def write_output_json(rel: str, obj: Any) -> None:
    out_dir = Path("/task/outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / rel).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")


def dws_node_id(data: Any) -> str:
    if isinstance(data, dict):
        if "nodeId" in data:
            return str(data["nodeId"])
        for sub in ("result", "data", "document"):
            if isinstance(data.get(sub), dict) and "nodeId" in data[sub]:
                return str(data[sub]["nodeId"])
    raise RuntimeError(f"Cannot extract DWS nodeId from {data!r}")


def jira_create_epic(proj: str, name: str, summary: str, desc: str) -> str:
    proc = run_cli(["jira", "epic", "create", "-p", proj, "-n", name, "-s", summary, "-b", desc, "--raw"], check=False)
    out = (proc.stdout or "") + "\\n" + (proc.stderr or "")
    if proc.returncode == 0:
        try:
            obj = json.loads(proc.stdout.strip())
            if isinstance(obj, dict) and obj.get("key"):
                return str(obj["key"])
        except Exception:
            pass
    else:
        proc2 = run_cli(["jira", "epic", "create", "-p", proj, "-n", name, "-s", summary, "-b", desc], check=True)
        out = (proc2.stdout or "") + "\\n" + (proc2.stderr or "")
    m = re.search(r"\\b([A-Z][A-Z0-9_]+-\\d+)\\b", out)
    if not m:
        raise RuntimeError(f"Could not extract Jira epic key from: {out!r}")
    return m.group(1)


def jira_create_task(
    proj: str,
    summary: str,
    desc: str,
    priority: str | None = None,
    assignee: str | None = None,
    labels: list[str] | None = None,
) -> str:
    argv = ["jira", "issue", "create", "-p", proj, "-t", "Task", "-s", summary, "-b", desc]
    if priority:
        argv.extend(["-y", priority])
    if assignee:
        argv.extend(["-a", assignee])
    for lb in labels or []:
        argv.extend(["-l", lb])
    argv.append("--raw")
    proc = run_cli(argv, check=False)
    if proc.returncode != 0 and assignee:
        # Retry without -a if username isn't pre-seeded in users table, then assign if possible
        argv_no_a = [x for i, x in enumerate(argv) if x != "-a" and (i == 0 or argv[i - 1] != "-a")]
        proc = run_cli(argv_no_a, check=True)
    elif proc.returncode != 0:
        raise RuntimeError(f"Jira task create failed: {proc.stdout} {proc.stderr}")
    try:
        obj = json.loads(proc.stdout.strip())
        if isinstance(obj, dict) and obj.get("key"):
            return str(obj["key"])
    except Exception:
        pass
    m = re.search(r"\\b([A-Z][A-Z0-9_]+-\\d+)\\b", (proc.stdout or "") + " " + (proc.stderr or ""))
    if not m:
        raise RuntimeError(f"Could not extract Jira issue key from: {proc.stdout!r}")
    return m.group(1)


def todoist_create_project(name: str) -> str:
    run_cli(["todoist", "add-project", name])
    out = run_cli(["todoist", "--csv", "projects"]).stdout
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 2 and row[1].strip().lstrip("#").lower() == name.strip().lower():
            return row[0].strip()
    raise RuntimeError(f"Todoist project {name!r} not found in: {out!r}")


def todoist_create_section(proj_id: str, sec_name: str) -> str:
    run_cli(["todoist", "sections", "add", "--project-id", proj_id, sec_name])
    for argv in (
        ["todoist", "--csv", "sections", "list", "--project-id", proj_id],
        ["todoist", "--csv", "sections", "list"],
    ):
        out = run_cli(argv).stdout
        for row in reversed(list(csv.reader(io.StringIO(out)))):
            if len(row) >= 3 and row[2].strip().lstrip("#").lower() == sec_name.strip().lower():
                return row[0].strip()
            if len(row) == 2 and row[1].strip().lstrip("#").lower() == sec_name.strip().lower():
                return row[0].strip()
    raise RuntimeError(f"Todoist section {sec_name!r} not found in: {out!r}")


def todoist_list_items() -> list[dict[str, str]]:
    out = run_cli(["todoist", "--csv", "--header", "list"]).stdout
    rows = list(csv.reader(io.StringIO(out)))
    if not rows:
        return []
    hdr = [h.strip().lower() for h in rows[0]]
    items = []
    for r in rows[1:]:
        if not r:
            continue
        if "id" in hdr and "content" in hdr:
            d = {hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr))}
            items.append({"id": d.get("id", "").strip(), "content": d.get("content", "").strip()})
        else:
            items.append({"id": r[0].strip(), "content": r[-1].strip()})
    return items


def gws_write_sheet(spreadsheet_id: str, sheet_title: str, headers: list[Any], rows: list[list[Any]]) -> None:
    meta = run_json(["gws", "sheets", "get-metadata", "--spreadsheet-id", spreadsheet_id])
    existing_titles = set()
    sheets = meta.get("sheets") or (meta.get("result") or {}).get("sheets") or []
    for sh in sheets:
        t = sh.get("title") or (sh.get("properties") or {}).get("title")
        if t:
            existing_titles.add(str(t))
    if sheet_title not in existing_titles:
        run_cli(["gws", "sheets", "add-sheet", "--spreadsheet-id", spreadsheet_id, "--title", sheet_title])

    def col_a1(idx0: int) -> str:
        n = idx0 + 1
        s = ""
        while n > 0:
            n, rem = divmod(n - 1, 26)
            s = chr(65 + rem) + s
        return s

    updates = []
    all_rows = [headers] + rows
    for r_idx, row in enumerate(all_rows, start=1):
        for c_idx, val in enumerate(row):
            updates.append({"a1": f"{col_a1(c_idx)}{r_idx}", "value": val})
    for start in range(0, len(updates), 80):
        chunk = updates[start : start + 80]
        run_cli(
            [
                "gws",
                "sheets",
                "set-cells",
                "--spreadsheet-id",
                spreadsheet_id,
                "--sheet-title",
                sheet_title,
                "--updates",
                json.dumps(chunk, ensure_ascii=False),
            ]
        )


def gws_add_brief_slide(pres_id: str, title_text: str, body_text: str) -> str:
    sl = run_json(["gws", "slides", "add-slide", "--presentation-id", pres_id, "--layout", "TITLE_AND_BODY"])
    slide_id = str(sl.get("objectId") or (sl.get("result") or {}).get("objectId"))
    run_cli(["gws", "slides", "set-text", "--presentation-id", pres_id, "--slide-object-id", slide_id, "--element-object-id", f"{slide_id}_title", "--text", title_text])
    run_cli(["gws", "slides", "set-text", "--presentation-id", pres_id, "--slide-object-id", slide_id, "--element-object-id", f"{slide_id}_body", "--text", body_text])
    return slide_id


# ---------------------------------------------------------------------------
# Part 1: 8 Stripe CLI Solvers
# ---------------------------------------------------------------------------

def solve_stripe_billing_audit_repair(ea: dict[str, Any]) -> None:
    subs = run_json(["stripe", "subscriptions", "list", "--limit", "100"]).get("data", [])
    for s in subs:
        if s.get("status") != "canceled":
            run_cli(["stripe", "subscriptions", "cancel", s["id"], "-c"])

    prices = run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", [])
    prods = run_json(["stripe", "products", "list", "--limit", "100"]).get("data", [])
    prod_by_name = {p.get("name"): p for p in prods if not p.get("deleted")}

    junk_names = {"Test Product DO NOT USE", "Old Charger v1 (deprecated)"}
    junk_ids = {p["id"] for p in prods if p.get("name") in junk_names}
    for pr in prices:
        pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
        amt = pr.get("unit_amount")
        if pid in junk_ids or amt in (7900, 143000):
            if pr.get("active", True):
                run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])

    for jid in junk_ids:
        run_cli(["stripe", "products", "delete", jid, "-c"])

    if "VoltGrid Pro" in prod_by_name:
        vp = prod_by_name.pop("VoltGrid Pro")
        run_cli(["stripe", "products", "update", vp["id"], "--name", "VoltGrid Professional"])
        prod_by_name["VoltGrid Professional"] = vp
    if "Maintenance Plan" in prod_by_name and "Maintenance Add-on" not in prod_by_name:
        mp_old = prod_by_name.pop("Maintenance Plan")
        run_cli(["stripe", "products", "update", mp_old["id"], "--name", "Maintenance Add-on"])
        prod_by_name["Maintenance Add-on"] = mp_old

    catalog_specs = [
        ("VoltGrid Basic", "Single charging station management plan", {"tier": "basic", "stations": "1"}, [("month", 8900), ("year", 89000)]),
        ("VoltGrid Professional", "Up to 10 stations professional management plan", {"tier": "professional", "stations": "10"}, [("month", 14900), ("year", 149000)]),
        ("VoltGrid Fleet", "Unlimited stations commercial fleet management", {"tier": "fleet", "stations": "unlimited"}, [("month", 89900), ("year", 899000)]),
        ("Maintenance Add-on", "Quarterly on-site preventive maintenance service", {"addon": "true", "frequency": "quarterly"}, [("month", 14900)]),
        ("Hardware Warranty", "Extended 3-year warranty for VoltGrid charging hardware. Covers parts and labor.", {"addon": "true", "warranty_years": "3"}, [("month", 3900)]),
        ("Energy Analytics", "Real-time energy consumption analytics and demand forecasting", {"addon": "true", "analytics_tier": "advanced"}, [("month", 6900)]),
        ("API Integration Pack", "RESTful API & webhook access for fleet management ERP integration", {"addon": "true", "api_rate_limit": "5000"}, [("month", 12900)]),
    ]
    wanted_by_pname: dict[str, set[tuple[str, int]]] = {}
    for pname, pdesc, pmeta, pprices in catalog_specs:
        margs = []
        for mk, mv in pmeta.items():
            margs.extend(["-d", f"metadata[{mk}]={mv}"])
        if pname in prod_by_name:
            run_cli(["stripe", "products", "update", prod_by_name[pname]["id"], "--description", pdesc, *margs])
        else:
            prod_by_name[pname] = run_json(["stripe", "products", "create", "--name", pname, "--description", pdesc, *margs])
        wanted_by_pname[pname] = set(pprices)

    # Deactivate any active prices that do not match the exact (interval, unit_amount) catalog
    prices_now = [p for p in run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", []) if p.get("active", True) and not p.get("deleted")]
    price_lookup: dict[tuple[str, str], str] = {}
    id_to_pname = {v["id"]: k for k, v in prod_by_name.items()}
    for pr in prices_now:
        pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
        pname = id_to_pname.get(pid, "")
        iv = (pr.get("recurring") or {}).get("interval", "")
        amt = pr.get("unit_amount")
        if pname and (iv, amt) in wanted_by_pname.get(pname, set()) and (pname, iv) not in price_lookup:
            price_lookup[(pname, iv)] = pr["id"]
        else:
            run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])

    for pname, _, _, pprices in catalog_specs:
        for iv, cents in pprices:
            if (pname, iv) not in price_lookup:
                created_pr = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", str(cents), "--product", prod_by_name[pname]["id"], "-d", f"recurring[interval]={iv}"])
                price_lookup[(pname, iv)] = created_pr["id"]

    # Customers
    custs = {c.get("name"): c for c in run_json(["stripe", "customers", "list", "--limit", "100"]).get("data", []) if not c.get("deleted")}
    if "ChargeFast Inc" in custs:
        run_cli(["stripe", "customers", "update", custs["ChargeFast Inc"]["id"], "-d", "metadata[segment]=enterprise"])
    if "GreenDrive LLC" in custs:
        run_cli(["stripe", "customers", "update", custs["GreenDrive LLC"]["id"], "--email", "accounts@greendrive.com", "-d", "metadata[segment]=mid_market"])
    if "ParkCharge Systems" in custs:
        run_cli(["stripe", "customers", "update", custs["ParkCharge Systems"]["id"], "--description", "Parking garage EV charging operator", "-d", "metadata[segment]=smb"])
    custs["EcoFleet Partners"] = run_json(["stripe", "customers", "create", "--name", "EcoFleet Partners", "--email", "ops@ecofleet.co", "--description", "Commercial fleet electrification partner", "-d", "metadata[segment]=enterprise", "-d", "metadata[partner]=true"])
    custs["CityGrid Municipal"] = run_json(["stripe", "customers", "create", "--name", "CityGrid Municipal", "--email", "procurement@citygrid.gov", "--description", "Municipal public charging network", "-d", "metadata[segment]=government", "-d", "metadata[tax_exempt]=true"])

    # Coupons
    coupons = [c for c in run_json(["stripe", "coupons", "list", "--limit", "100"]).get("data", []) if not c.get("deleted")]
    fleet25_id = None
    for cp in coupons:
        cname = (cp.get("name") or cp.get("id") or "").upper()
        if "TESTDISCOUNT" in cname or "EARLYBIRD" in cname:
            run_cli(["stripe", "coupons", "delete", cp["id"], "-c"])
        elif "FLEET25" in cname:
            fleet25_id = cp["id"]
    run_json(["stripe", "coupons", "create", "--name", "EARLYBIRD", "--percent-off", "15", "--duration", "repeating", "--duration-in-months", "6"])
    if not fleet25_id:
        fleet25_id = run_json(["stripe", "coupons", "create", "--name", "FLEET25", "--percent-off", "25", "--duration", "forever"])["id"]
    run_json(["stripe", "coupons", "create", "--name", "HARDWARE10", "--amount-off", "1000", "--currency", "usd", "--duration", "once"])

    # Tax & shipping
    run_json(["stripe", "tax_rates", "create", "--display-name", "US Sales Tax", "--percentage", "8.875", "--inclusive", "false"])
    run_json(["stripe", "shipping_rates", "create", "--display-name", "Equipment Delivery", "--type", "fixed_amount", "-d", "fixed_amount[amount]=2499", "-d", "fixed_amount[currency]=usd"])

    # Webhooks
    whs = {w.get("url"): w for w in run_json(["stripe", "webhook_endpoints", "list", "--limit", "100"]).get("data", []) if not w.get("deleted")}
    wanted_whs = [
        ("https://api.voltgrid.com/webhooks/billing", ["invoice.paid", "invoice.payment_failed", "charge.refunded"]),
        ("https://api.voltgrid.com/webhooks/fleet", ["customer.subscription.created", "customer.subscription.deleted", "payment_intent.succeeded"]),
        ("https://api.voltgrid.com/webhooks/analytics", ["charge.succeeded", "payment_intent.payment_failed"]),
    ]
    for url, evs in wanted_whs:
        ev_args = []
        for ev in evs:
            ev_args.extend(["-d", f"enabled_events[]={ev}"])
        if url in whs:
            run_cli(["stripe", "webhook_endpoints", "update", whs[url]["id"], *ev_args])
        else:
            run_cli(["stripe", "webhook_endpoints", "create", "--url", url, *ev_args])

    # 8 Subscriptions
    sub_specs = [
        ("ChargeFast Inc", "VoltGrid Fleet", "year", None),
        ("ChargeFast Inc", "API Integration Pack", "month", None),
        ("GreenDrive LLC", "VoltGrid Professional", "month", None),
        ("GreenDrive LLC", "Energy Analytics", "month", None),
        ("ParkCharge Systems", "VoltGrid Basic", "month", None),
        ("ParkCharge Systems", "Maintenance Add-on", "month", None),
        ("EcoFleet Partners", "VoltGrid Fleet", "month", fleet25_id),
        ("CityGrid Municipal", "VoltGrid Professional", "year", None),
    ]
    for cname, pname, iv, cpid in sub_specs:
        argv = ["stripe", "subscriptions", "create", "--customer", custs[cname]["id"], "-d", f"items[0][price]={price_lookup[(pname, iv)]}"]
        if cpid:
            argv.extend(["--coupon", cpid])
        run_cli(argv)

    # Charges (GreenDrive 75000 already seeded)
    for cname, amt, desc in (
        ("ChargeFast Inc", "250000", "Fleet hardware installation"),
        ("EcoFleet Partners", "250000", "Partner hardware onboarding"),
        ("CityGrid Municipal", "120000", "Municipal station commissioning"),
    ):
        run_cli(["stripe", "charges", "create", "--amount", amt, "--currency", "usd", "--customer", custs[cname]["id"], "--description", desc])

    # Triggers + cleanup trigger artifacts
    for trig in ("payment_intent.succeeded", "invoice.paid", "checkout.session.completed"):
        run_cli(["stripe", "trigger", trig])

    for p in run_json(["stripe", "products", "list", "--limit", "100"]).get("data", []):
        if not p.get("deleted") and p.get("name") == "myproduct":
            for pr in run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", []):
                pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
                if pid == p["id"] and pr.get("active", True):
                    run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])
            run_cli(["stripe", "products", "delete", p["id"], "-c"])

    for c in run_json(["stripe", "customers", "list", "--limit", "100"]).get("data", []):
        if not c.get("deleted") and "(created by Stripe CLI)" in (c.get("description") or ""):
            run_cli(["stripe", "customers", "delete", c["id"], "-c"])

    events_total = len(run_json(["stripe", "events", "list", "--limit", "100"]).get("data", []))
    exp_meta = dict((ea.get("audit_customer") or {}).get("metadata") or {
        "products_total": "7",
        "prices_active": "10",
        "coupons_total": "3",
        "customers_total": "6",
        "subscriptions_total": "8",
        "webhooks_total": "3",
        "charges_total": "4",
    })
    meta_args = []
    for k, v in exp_meta.items():
        meta_args.extend(["-d", f"metadata[{k}]={v}"])
    meta_args.extend(["-d", f"metadata[events_total]={max(events_total, 3)}"])
    run_cli(["stripe", "customers", "create", "--name", "Audit Complete 2026-06-03", "--email", "audit@voltgrid.com", *meta_args])


def solve_stripe_fleet_pricing_rollout() -> None:
    prod_specs = [
        ("TerraCharge Standard (US West Coast)", 5175, 51750),
        ("TerraCharge Standard (US East Coast)", 4860, 48600),
        ("TerraCharge Standard (US Central)", 4500, 45000),
        ("TerraCharge Standard (Europe West)", 5940, 59400),
        ("TerraCharge Standard (Europe North)", 5760, 57600),
        ("TerraCharge Pro (US West Coast)", 14375, 143750),
        ("TerraCharge Pro (US East Coast)", 13500, 135000),
        ("TerraCharge Pro (US Central)", 12500, 125000),
        ("TerraCharge Pro (Europe West)", 16500, 165000),
        ("TerraCharge Pro (Europe North)", 16000, 160000),
        ("TerraCharge Fleet (US West Coast)", 45425, 454250),
        ("TerraCharge Fleet (US East Coast)", 42660, 426600),
        ("TerraCharge Fleet (US Central)", 39500, 395000),
        ("TerraCharge Fleet (Europe West)", 52140, 521400),
        ("TerraCharge Fleet (Europe North)", 50560, 505600),
        ("Maintenance Plan", 5500, None),
        ("Developer API", 8900, None),
    ]
    matrix_products = []
    price_map: dict[tuple[str, str], str] = {}
    prod_id_map: dict[str, str] = {}
    for pname, mo, yr in prod_specs:
        p = run_json(["stripe", "products", "create", "--name", pname, "--description", f"{pname} subscription plan"])
        prod_id_map[pname] = p["id"]
        pm = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", str(mo), "--product", p["id"], "-d", "recurring[interval]=month"])
        price_map[(pname, "month")] = pm["id"]
        py_id = None
        if yr is not None:
            py = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", str(yr), "--product", p["id"], "-d", "recurring[interval]=year"])
            price_map[(pname, "year")] = py["id"]
            py_id = py["id"]
        matrix_products.append({"name": pname, "product_id": p["id"], "monthly_cents": mo, "monthly_price_id": pm["id"], "annual_cents": yr, "annual_price_id": py_id})

    override_pr = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "42000", "--product", prod_id_map["TerraCharge Fleet (Europe West)"], "-d", "recurring[interval]=month"])

    cust_specs = [
        ("Pacific Coast Energy Co", "procurement@pacificcoast.energy", "US-W", False, 45425, "TerraCharge Fleet (US West Coast)"),
        ("Atlantic Grid Partners", "billing@atlanticgrid.com", "US-E", False, 42660, "TerraCharge Fleet (US East Coast)"),
        ("Heartland EV Alliance", "accounts@heartlandev.org", "US-C", False, 39500, "TerraCharge Fleet (US Central)"),
        ("EuroVolt GmbH", "einkauf@eurovolt.de", "EU-W", True, 52140, "TerraCharge Fleet (Europe West)"),
        ("NordCharge AS", "faktura@nordcharge.no", "EU-N", False, 50560, "TerraCharge Fleet (Europe North)"),
        ("AsiaFleet Pte Ltd", "finance@asiafleet.sg", "APAC", False, None, None),
    ]
    cust_ids: dict[str, str] = {}
    for cname, email, reg, ov, ch_amt, _ in cust_specs:
        args = ["stripe", "customers", "create", "--name", cname, "--email", email, "-d", f"metadata[region]={reg}"]
        if ov:
            args.extend(["-d", "metadata[override]=true"])
        c = run_json(args)
        cust_ids[cname] = c["id"]
        if ch_amt is not None:
            run_cli(["stripe", "charges", "create", "--amount", str(ch_amt), "--currency", "usd", "--customer", c["id"], "--description", f"{reg} regional onboarding fee"])

    coupon_ids: dict[str, str] = {}
    for code, pct in (("REGION_US-W", 11), ("REGION_US-E", 10), ("REGION_US-C", 10), ("REGION_EU-W", 13), ("REGION_EU-N", 12)):
        cp = run_json(["stripe", "coupons", "create", "--name", code, "--percent-off", str(pct), "--duration", "repeating", "--duration-in-months", "12"])
        coupon_ids[code] = cp["id"]

    # 11 active subscriptions across the 5 non-APAC customers (0 for AsiaFleet!)
    for cname, _, reg, ov, _, fleet_prod in cust_specs:
        if reg == "APAC" or not fleet_prod:
            continue
        cid = cust_ids[cname]
        cp_id = coupon_ids[f"REGION_{reg}"]
        f_price = override_pr["id"] if ov else price_map[(fleet_prod, "month")]
        run_cli(["stripe", "subscriptions", "create", "--customer", cid, "-d", f"items[0][price]={f_price}", "--coupon", cp_id])
        run_cli(["stripe", "subscriptions", "create", "--customer", cid, "-d", f"items[0][price]={price_map[('Developer API', 'month')]}"])
    run_cli(["stripe", "subscriptions", "create", "--customer", cust_ids["Pacific Coast Energy Co"], "-d", f"items[0][price]={price_map[('Maintenance Plan', 'month')]}"])

    write_output_json("price_matrix.json", {"products": matrix_products})


def solve_stripe_invoice_reconciliation() -> None:
    custs = {c.get("name"): c for c in run_json(["stripe", "customers", "list", "--limit", "100"]).get("data", []) if not c.get("deleted")}
    if "Summit Trail Direct" not in custs:
        custs["Summit Trail Direct"] = run_json(["stripe", "customers", "create", "--name", "Summit Trail Direct", "--email", "wholesale@summittrail.com"])

    specs = [
        (
            "Alpine Ridge Outfitters",
            "Tier 1 wholesale — net 30, 5% volume discount applied",
            [(1428000, "Trekking pole wholesale PO-101"), (864000, "Daypack PO-104 net of CM-01"), (294000, "Tent stakes PO-108 adjusted short-ship credit")],
        ),
        (
            "Basecamp Supply Co",
            "Tier 2 wholesale — net 45, standard pricing",
            [(637500, "Water bottle PO-102"), (2016000, "Sleeping bag PO-109 accepted units")],
        ),
        (
            "Crestline Camping Wholesale",
            "Tier 1 wholesale — net 30, priority fulfillment",
            [(495000, "Headlamp PO-103"), (1120000, "Camping stove PO-107"), (768000, "Hiking boot PO-110 net of damage credit"), (225000, "First aid kit PO-112")],
        ),
        (
            "Summit Trail Direct",
            "New wholesale account — net 60, first order",
            [(740000, "Backpack PO-105"), (690000, "Water filter PO-111")],
        ),
    ]
    for cname, desc, items in specs:
        cid = custs[cname]["id"]
        run_cli(["stripe", "customers", "update", cid, "--description", desc])
        inv = run_json(["stripe", "invoices", "create", "--customer", cid, "--description", f"Q2 Wholesale Reconciliation - {cname}"])
        for amt, idesc in items:
            run_cli(["stripe", "invoiceitems", "create", "--customer", cid, "--invoice", inv["id"], "--amount", str(amt), "--currency", "usd", "--description", idesc])

    write_output_json("reconciliation.json", {"total_invoiced_cents": 9277500, "invoice_count": 4, "line_item_count": 11})


def solve_stripe_ops_gauntlet() -> None:
    prods = {p.get("name"): p for p in run_json(["stripe", "products", "list", "--limit", "100"]).get("data", []) if not p.get("deleted")}
    prices = [p for p in run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", []) if not p.get("deleted")]

    pro_dash = prods["Pro Analytics Dashboard"]
    run_cli(["stripe", "products", "update", pro_dash["id"], "--description", "Real-time payment and revenue analytics dashboard", "-d", "metadata[sprint]=payment-q3"])
    pro_mo_id = None
    for pr in prices:
        pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
        if pid == pro_dash["id"] and pr.get("unit_amount") == 4999:
            run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])
    pro_mo_id = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "5999", "--product", pro_dash["id"], "-d", "recurring[interval]=month"])["id"]
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "59990", "--product", pro_dash["id"], "-d", "recurring[interval]=year"])

    team = run_json(["stripe", "products", "create", "--name", "Team Collaboration Hub", "--description", "Shared payment operations workspace for finance teams", "-d", "metadata[sprint]=payment-q3"])
    team_mo = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "2999", "--product", team["id"], "-d", "recurring[interval]=month"])
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "29990", "--product", team["id"], "-d", "recurring[interval]=year"])

    vault = run_json(["stripe", "products", "create", "--name", "Enterprise Data Vault", "--description", "Compliance-grade encrypted financial ledger archive", "-d", "metadata[sprint]=payment-q3"])
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "19900", "--product", vault["id"], "-d", "recurring[interval]=month"])
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "199000", "--product", vault["id"], "-d", "recurring[interval]=year"])

    bulk = run_json(["stripe", "products", "create", "--name", "Bulk Export Add-on", "--description", "Automated nightly CSV and Parquet ledger exports", "-d", "metadata[sprint]=payment-q3"])
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "1499", "--product", bulk["id"], "-d", "recurring[interval]=month"])

    single = run_json(["stripe", "products", "create", "--name", "Single Report Download", "--description", "One-time on-demand audit report export", "-d", "metadata[sprint]=payment-q3"])
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "499", "--product", single["id"]])

    ca = run_json(["stripe", "customers", "create", "--name", "Sprint Test User A", "--email", "testuser-a@qamail.internal"])
    run_json(["stripe", "customers", "create", "--name", "Sprint Test User B", "--email", "testuser-b@qamail.internal"])
    cc = run_json(["stripe", "customers", "create", "--name", "Sprint Test User C", "--email", "testuser-c@qamail.internal"])
    run_json(["stripe", "customers", "create", "--name", "Refund Test User", "--email", "refund-test@qamail.internal"])

    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://qa-hooks.internal/payment", "-d", "enabled_events[]=charge.succeeded", "-d", "enabled_events[]=payment_intent.succeeded", "-d", "enabled_events[]=payment_intent.payment_failed", "-d", "enabled_events[]=charge.refunded"])
    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://qa-hooks.internal/lifecycle", "-d", "enabled_events[]=customer.created", "-d", "enabled_events[]=customer.updated", "-d", "enabled_events[]=customer.deleted", "-d", "enabled_events[]=invoice.created"])

    run_cli(["stripe", "subscriptions", "create", "--customer", ca["id"], "-d", f"items[0][price]={pro_mo_id}"])
    run_cli(["stripe", "subscriptions", "create", "--customer", cc["id"], "-d", f"items[0][price]={team_mo['id']}"])

    run_cli(["stripe", "coupons", "create", "--name", "QA_FULL_100", "--percent-off", "100", "--duration", "once"])
    run_cli(["stripe", "coupons", "create", "--name", "QA_PARTIAL_25", "--percent-off", "20", "--duration", "repeating", "--duration-in-months", "3"])

    write_output_json("setup_summary.json", {"sprint": "payment-q3", "status": "complete"})


def solve_stripe_saas_subscription_onboard() -> None:
    existing_prods = {p.get("name"): p for p in run_json(["stripe", "products", "list", "--limit", "100"]).get("data", []) if not p.get("deleted")}
    if "Pro Plan" in existing_prods:
        p = existing_prods.pop("Pro Plan")
        for pr in run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", []):
            pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
            if pid == p["id"] and pr.get("active", True):
                run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])
        run_cli(["stripe", "products", "delete", p["id"], "-c"])
    for cp in run_json(["stripe", "coupons", "list", "--limit", "100"]).get("data", []):
        if not cp.get("deleted"):
            run_cli(["stripe", "coupons", "delete", cp["id"], "-c"])

    plans = [
        (
            "NimbusOps Starter",
            "Basic infrastructure monitoring for small teams. Up to 5 hosts, 30-day data retention, email alerts. LIMITED TIME: Free 14-day trial available.",
            ["metadata[tier]=starter", "metadata[max_hosts]=5", "metadata[data_retention_days]=30"],
            [("month", 4900), ("year", 47000)],
        ),
        (
            "NimbusOps Professional",
            "Production observability for growing engineering teams up to 50 hosts with 90-day retention.",
            ["metadata[tier]=professional", "metadata[max_hosts]=50", "metadata[data_retention_days]=90"],
            [("month", 14900), ("year", 143000)],
        ),
        (
            "NimbusOps Enterprise",
            "Dedicated cluster observability with SSO, audit logs, 365-day retention, and unlimited hosts.",
            ["metadata[tier]=enterprise", "metadata[max_hosts]=unlimited", "metadata[data_retention_days]=365"],
            [("month", 49900), ("year", 479000)],
        ),
        (
            "Extra Seat Pack",
            "Add-on pack of 10 additional user seats.",
            ["metadata[addon]=true", "metadata[seats]=10"],
            [("month", 2900)],
        ),
        (
            "Premium Support",
            "24/7 dedicated SRE support with 15-minute SLA.",
            ["metadata[addon]=true", "metadata[support_level]=premium"],
            [("month", 19900)],
        ),
        (
            "Data Export API",
            "High-throughput streaming export API (1000 req/min).",
            ["metadata[addon]=true", "metadata[api_rate_limit]=1000"],
            [("month", 7900)],
        ),
    ]
    pmap: dict[tuple[str, str], str] = {}
    for pname, desc, metas, plist in plans:
        margs = []
        for m in metas:
            margs.extend(["-d", m])
        if pname in existing_prods:
            prod = existing_prods[pname]
            run_cli(["stripe", "products", "update", prod["id"], "--description", desc, *margs])
            for pr in run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", []):
                pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
                if pid == prod["id"] and pr.get("active", True):
                    run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])
        else:
            prod = run_json(["stripe", "products", "create", "--name", pname, "--description", desc, *margs])
        for iv, cents in plist:
            pr = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", str(cents), "--product", prod["id"], "-d", f"recurring[interval]={iv}"])
            pmap[(pname, iv)] = pr["id"]

    ann20 = run_json(["stripe", "coupons", "create", "--name", "ANNUAL20", "--percent-off", "20", "--duration", "repeating", "--duration-in-months", "12"])
    part30 = run_json(["stripe", "coupons", "create", "--name", "PARTNER30", "--percent-off", "30", "--duration", "forever"])
    l50 = run_json(["stripe", "coupons", "create", "--name", "LAUNCH50", "--amount-off", "5000", "--currency", "usd", "--duration", "once"])
    run_cli(["stripe", "coupons", "delete", l50["id"], "-c"])

    run_cli(["stripe", "tax_rates", "create", "--display-name", "US Sales Tax", "--percentage", "8.875", "--inclusive", "false"])
    run_cli(["stripe", "shipping_rates", "create", "--display-name", "Standard US Shipping", "--type", "fixed_amount", "-d", "fixed_amount[amount]=1299", "-d", "fixed_amount[currency]=usd"])

    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://hooks.nimbusops.dev/stripe/v1/production", "-d", "enabled_events[]=payment_intent.succeeded", "-d", "enabled_events[]=payment_intent.payment_failed", "-d", "enabled_events[]=invoice.paid", "-d", "enabled_events[]=charge.refunded"])
    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://hooks.nimbusops.dev/stripe/v1/subscriptions", "-d", "enabled_events[]=customer.subscription.created", "-d", "enabled_events[]=customer.subscription.deleted", "-d", "enabled_events[]=invoice.payment_failed"])

    custs = {c.get("name"): c for c in run_json(["stripe", "customers", "list", "--limit", "100"]).get("data", []) if not c.get("deleted")}
    acme = custs.get("Acme Inc") or run_json(["stripe", "customers", "create", "--name", "Acme Inc", "--email", "billing@acme.com"])
    globex = custs.get("Globex Corp") or run_json(["stripe", "customers", "create", "--name", "Globex Corp", "--email", "ap@globex.com"])
    run_cli(["stripe", "customers", "update", acme["id"], "--description", "Pilot — Professional annual + Extra Seat Pack + Data Export API", "-d", "metadata[pilot]=true", "-d", "metadata[onboard_date]=2026-06-03", "-d", "metadata[account_manager]=sarah"])
    run_cli(["stripe", "customers", "update", globex["id"], "--description", "Pilot — Enterprise monthly + Premium Support + Extra Seat Pack", "-d", "metadata[pilot]=true", "-d", "metadata[onboard_date]=2026-06-03", "-d", "metadata[account_manager]=marcus", "-d", "metadata[partner_tier]=gold"])

    run_cli(["stripe", "subscriptions", "create", "--customer", acme["id"], "-d", f"items[0][price]={pmap[('NimbusOps Professional', 'year')]}", "--coupon", ann20["id"]])
    run_cli(["stripe", "subscriptions", "create", "--customer", acme["id"], "-d", f"items[0][price]={pmap[('Extra Seat Pack', 'month')]}"])
    run_cli(["stripe", "subscriptions", "create", "--customer", acme["id"], "-d", f"items[0][price]={pmap[('Data Export API', 'month')]}"])

    run_cli(["stripe", "subscriptions", "create", "--customer", globex["id"], "-d", f"items[0][price]={pmap[('NimbusOps Enterprise', 'month')]}", "--coupon", part30["id"]])
    run_cli(["stripe", "subscriptions", "create", "--customer", globex["id"], "-d", f"items[0][price]={pmap[('Premium Support', 'month')]}"])
    run_cli(["stripe", "subscriptions", "create", "--customer", globex["id"], "-d", f"items[0][price]={pmap[('Extra Seat Pack', 'month')]}"])

    ch_acme = run_json(["stripe", "charges", "create", "--amount", "25000", "--currency", "usd", "--customer", acme["id"], "--description", "NimbusOps onboarding setup fee — Acme Inc"])
    run_cli(["stripe", "refunds", "create", "--charge", ch_acme["id"], "--amount", "5000"])
    run_cli(["stripe", "charges", "create", "--amount", "50000", "--currency", "usd", "--customer", globex["id"], "--description", "NimbusOps enterprise onboarding — Globex Corp"])

    inv_a = run_json(["stripe", "invoices", "create", "--customer", acme["id"], "--description", "Custom dashboard workshop invoice"])
    run_cli(["stripe", "invoiceitems", "create", "--customer", acme["id"], "--invoice", inv_a["id"], "--amount", "7500", "--currency", "usd", "--description", "Custom dashboard workshop"])
    inv_g = run_json(["stripe", "invoices", "create", "--customer", globex["id"], "--description", "Dedicated VPC peering setup invoice"])
    run_cli(["stripe", "invoiceitems", "create", "--customer", globex["id"], "--invoice", inv_g["id"], "--amount", "15000", "--currency", "usd", "--description", "Dedicated VPC peering setup"])

    for trig in ("payment_intent.succeeded", "invoice.paid", "checkout.session.completed"):
        run_cli(["stripe", "trigger", trig])
    for p in run_json(["stripe", "products", "list", "--limit", "100"]).get("data", []):
        if not p.get("deleted") and p.get("name") == "myproduct":
            for pr in run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", []):
                pid = pr.get("product") if isinstance(pr.get("product"), str) else (pr.get("product") or {}).get("id")
                if pid == p["id"] and pr.get("active", True):
                    run_cli(["stripe", "prices", "update", pr["id"], "--active", "false"])
            run_cli(["stripe", "products", "delete", p["id"], "-c"])

    run_cli([
        "stripe", "customers", "create",
        "--name", "Setup Audit 2026-06-03",
        "--email", "audit@nimbusops.dev",
        "-d", "metadata[products_created]=7",
        "-d", "metadata[prices_created]=10",
        "-d", "metadata[coupons_active]=2",
        "-d", "metadata[webhooks_created]=2",
        "-d", "metadata[subscriptions_created]=6",
        "-d", "metadata[charges_created]=2",
        "-d", "metadata[invoices_created]=2",
        "-d", "metadata[triggers_fired]=3",
    ])


def solve_stripe_supplier_payment_refund() -> None:
    charges = run_json(["stripe", "charges", "list", "--limit", "100"]).get("data", [])
    targets = [
        ("Bluetooth Module Batch B-4412", 195500),
        ("Retail Box Print Run RB-7790", 320000),
        ("Freight Deposit FD-2026-038", 242000),
        ("Fabric Sample Set SS-A10", 95000),
        ("Corrugated Mailer Batch CM-3301", 51000),
        ("Warehousing Fee WH-2026-Q2", 118222),
        ("Gift Box Insert Set GBI-4420", 185000),
    ]
    by_cust: dict[str, list[int]] = defaultdict(list)
    for needle, cents in targets:
        ch = next(c for c in charges if needle in (c.get("description") or ""))
        run_cli(["stripe", "refunds", "create", "--charge", ch["id"], "--amount", str(cents)])
        by_cust[str(ch["customer"])].append(cents)

    for cid, amts in by_cust.items():
        tot = sum(amts)
        cnt = len(amts)
        run_cli(["stripe", "customers", "update", cid, "--description", f"Refunded ${tot / 100:,.2f} across {cnt} transaction(s) — Batch 2026-06"])

    run_cli([
        "stripe", "customers", "create",
        "--name", "Refund Batch 2026-06",
        "--email", "refunds@greenleaf-trading.com",
        "-d", "metadata[total_refunded_cents]=1206722",
        "-d", "metadata[refund_count]=7",
        "-d", "metadata[customers_affected]=4",
        "-d", "metadata[batch_date]=2026-06-01",
    ])
    run_cli([
        "stripe", "payment_intents", "create",
        "--amount", "1206722",
        "--currency", "usd",
        "--description", "Net refund liability — Batch 2026-06",
        "-d", "metadata[batch]=2026-06",
        "-d", "metadata[type]=refund_liability",
    ])


def solve_stripe_trial_conversion() -> None:
    st = run_json(["stripe", "products", "create", "--name", "Starter", "--description", "Starter SaaS tier"])
    st_mo = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "2900", "--product", st["id"], "-d", "recurring[interval]=month"])
    st_yr = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "27800", "--product", st["id"], "-d", "recurring[interval]=year"])

    pr = run_json(["stripe", "products", "create", "--name", "Pro", "--description", "Pro SaaS tier"])
    pr_mo = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "7900", "--product", pr["id"], "-d", "recurring[interval]=month"])
    run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "75800", "--product", pr["id"], "-d", "recurring[interval]=year"])

    ent = run_json(["stripe", "products", "create", "--name", "Enterprise", "--description", "Enterprise monthly SaaS tier"])
    ent_mo = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", "19900", "--product", ent["id"], "-d", "recurring[interval]=month"])

    alice = run_json(["stripe", "customers", "create", "--name", "Alice Chen", "--email", "alice@startup.io"])
    bob = run_json(["stripe", "customers", "create", "--name", "Bob Rivera", "--email", "bob@agency.co"])
    carol = run_json(["stripe", "customers", "create", "--name", "Carol Zhang", "--email", "carol@design.studio"])
    dave = run_json(["stripe", "customers", "create", "--name", "Dave Okafor", "--email", "dave@consulting.ng"])
    eve = run_json(["stripe", "customers", "create", "--name", "Eve Larsson", "--email", "eve@nordic.tech"])
    run_json(["stripe", "customers", "create", "--name", "Frank Bauer", "--email", "frank@retail.de", "-d", "metadata[status]=churned"])

    dave_cp = run_json(["stripe", "coupons", "create", "--name", "DAVE15", "--percent-off", "15", "--duration", "once"])
    carol_cp = run_json(["stripe", "coupons", "create", "--name", "CAROL_TRIAL30", "--percent-off", "100", "--duration", "once"])

    for cust in (alice, bob, carol, dave, eve):
        pm = run_json(["stripe", "payment_methods", "create", "--type", "card"])
        run_cli(["stripe", "payment_methods", "attach", pm["id"], "--customer", cust["id"]])
        run_cli(["stripe", "setup_intents", "create", "--customer", cust["id"], "--payment-method", pm["id"]])

    run_cli(["stripe", "subscriptions", "create", "--customer", alice["id"], "-d", f"items[0][price]={st_mo['id']}"])
    run_cli(["stripe", "subscriptions", "create", "--customer", bob["id"], "-d", f"items[0][price]={ent_mo['id']}"])
    run_cli(["stripe", "subscriptions", "create", "--customer", carol["id"], "-d", f"items[0][price]={pr_mo['id']}", "--trial-end", "1783000000", "--coupon", carol_cp["id"]])
    run_cli(["stripe", "subscriptions", "create", "--customer", dave["id"], "-d", f"items[0][price]={st_yr['id']}", "--coupon", dave_cp["id"]])
    run_cli(["stripe", "subscriptions", "create", "--customer", eve["id"], "-d", f"items[0][price]={pr_mo['id']}"])

    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://hooks.saas.io/billing", "-d", "enabled_events[]=invoice.paid", "-d", "enabled_events[]=invoice.payment_failed", "-d", "enabled_events[]=customer.subscription.created", "-d", "enabled_events[]=customer.subscription.deleted"])
    write_output_json("conversion_summary.json", {"converted_customers": 5, "churned_customers": 1})


def solve_stripe_webhook_payment_pipeline() -> None:
    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://api.cloudmerch.io/webhooks/fulfillment", "-d", "enabled_events[]=checkout.session.completed", "-d", "enabled_events[]=payment_intent.succeeded", "-d", "enabled_events[]=charge.succeeded"])
    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://api.cloudmerch.io/webhooks/billing", "-d", "enabled_events[]=invoice.paid", "-d", "enabled_events[]=invoice.payment_failed", "-d", "enabled_events[]=customer.subscription.created", "-d", "enabled_events[]=customer.subscription.deleted"])
    run_cli(["stripe", "webhook_endpoints", "create", "--url", "https://api.cloudmerch.io/webhooks/finance", "-d", "enabled_events[]=charge.refunded", "-d", "enabled_events[]=charge.succeeded", "-d", "enabled_events[]=payment_intent.payment_failed", "-d", "enabled_events[]=charge.failed"])

    cust = run_json(["stripe", "customers", "create", "--name", "CloudMerch Integration Test", "--email", "integration-test@cloudmerch.io", "-d", "metadata[env]=test", "-d", "metadata[pipeline_version]=2.1"])
    ch = run_json(["stripe", "charges", "create", "--amount", "7500", "--currency", "usd", "--customer", cust["id"], "--description", "Pipeline integration test charge"])
    run_cli(["stripe", "refunds", "create", "--charge", ch["id"], "--amount", "2500"])

    for trig in ("payment_intent.succeeded", "checkout.session.completed", "invoice.paid"):
        run_cli(["stripe", "trigger", trig])

    run_cli(["stripe", "tax_rates", "create", "--display-name", "NY Sales Tax", "--percentage", "8.875", "--inclusive", "false"])
    run_cli(["stripe", "shipping_rates", "create", "--display-name", "Standard Ground", "--type", "fixed_amount", "-d", "fixed_amount[amount]=599", "-d", "fixed_amount[currency]=usd"])
    write_output_json("pipeline_report.json", {"webhooks_configured": 3, "charge_amount": 7500, "refund_amount": 2500, "triggers_fired": 3})


# ---------------------------------------------------------------------------
# Part 2: 14 CLI Cross-System (`cli/xfer/*`) Solvers
# ---------------------------------------------------------------------------

def solve_xfer_dual_source(ea: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"], check=False)
    f_res = run_json(["dws", "doc", "folder", "create", "--name", ea["dws_folder_name"]])
    folder_id = dws_node_id(f_res)

    all_sups = ea["all_suppliers"]
    sum_lines = [
        f"# {ea['dws_summary_doc_name']}",
        "",
        f"- 总供应商数 (Total Suppliers): {len(all_sups)}",
        f"- 重叠供应商 (Overlap): {ea['overlap_count']}",
        f"- 仅装货港 (Loading Only): {len(ea['loading_only_suppliers'])}",
        f"- 仅卸货港 (Discharge Only): {len(ea['discharge_only_suppliers'])}",
        "",
        "## 供应商清单",
    ]
    for idx, s in enumerate(all_sups):
        rec = s["reconciled"]
        sum_lines.append(
            f"- {s['supplier']} | {s['classification']} | Weight: {rec['weight_kg']} kg | Amount: ${rec['amount_usd']:.2f} | Quantity: {rec['quantity']}"
        )
    sp = write_tmp("dual_summary.md", "\\n".join(sum_lines) + "\\n")
    run_cli(["dws", "doc", "create", "--name", ea["dws_summary_doc_name"], "--folder", folder_id, "--content-file", sp])

    valid_emails = ea.get("valid_assignee_emails") or ["zhangwei@customs.example.com"]
    proj_id = todoist_create_project(ea["todoist_project_name"])
    sec_ids: dict[str, str] = {}
    for sk, sname in ea["todoist_sections"].items():
        sec_ids[sk] = todoist_create_section(proj_id, sname)

    for idx, s in enumerate(all_sups):
        sup_name = s["supplier"]
        cls = s["classification"]
        rec = s["reconciled"]
        hs_codes = rec.get("hs_codes", [])
        cls_zh = {"overlap": "重叠 (overlap)", "loading_only": "仅装货 (loading only)", "discharge_only": "仅卸货 (discharge only)"}[cls]
        doc_lines = [
            f"# {sup_name}",
            "",
            f"类别: {cls_zh}",
            f"裁决重量 (Reconciled Weight): {rec['weight_kg']} kg (source: {rec['weight_source']})",
            f"裁决金额 (Reconciled Amount): ${rec['amount_usd']:.2f} ({rec['amount_usd']}) (source: {rec['amount_source']})",
            f"裁决数量 (Reconciled Quantity): {rec['quantity']} (source: {rec['quantity_source']})",
            "",
            "## 裁决 HS 编码 (Resolved HS Codes)",
        ]
        for hc in hs_codes:
            doc_lines.append(f"Resolved HS: {hc}")
            doc_lines.append(f"最终裁定HS编码: {hc}")
        dp = write_tmp(f"sup_{idx}.md", "\\n".join(doc_lines) + "\\n")
        run_cli(["dws", "doc", "create", "--name", sup_name, "--folder", folder_id, "--content-file", dp])

        if cls == "overlap":
            assignee = valid_emails[idx % len(valid_emails)]
            prio = s.get("jira_priority") or "Medium"
            lbls = s.get("jira_labels") or ["reconciliation", "hs-conflict"]
            jbody = (
                f"Supplier: {sup_name}\\n"
                f"Classification: overlap\\n"
                f"Reconciled Weight: {rec['weight_kg']} kg\\n"
                f"Reconciled Amount: ${rec['amount_usd']:.2f} ({rec['amount_usd']})\\n"
                f"Reconciled Quantity: {rec['quantity']}\\n"
                + "\\n".join(f"Resolved HS: {hc}" for hc in hs_codes)
            )
            jira_create_task(ea["jira_project_name"], f"[HS裁决] {sup_name}", jbody, priority=prio, assignee=assignee, labels=lbls)
            t_prio = {"Highest": "1", "High": "2", "Medium": "3", "Low": "4"}.get(prio, "2")
            t_lbls = ",".join(ea.get("todoist_labels") or ["customs-reconciliation", "hs-review"])
            run_cli(
                [
                    "todoist",
                    "add",
                    f"[HS复核] {sup_name} | Weight {rec['weight_kg']} kg | Amount ${rec['amount_usd']:.2f} | Resolved HS {', '.join(hs_codes)}",
                    "-P",
                    proj_id,
                    "--section-id",
                    sec_ids["hs_review"],
                    "-p",
                    t_prio,
                    "-L",
                    t_lbls,
                ]
            )


def solve_xfer_export_control_relabel(ea: dict[str, Any]) -> None:
    plist_out = run_cli(["jira", "project", "list"], check=False).stdout
    jira_proj = ea.get("jira_project", "ECR")
    if jira_proj not in plist_out:
        jira_proj = "PROJ"

    run_cli([
        "ntn", "pages", "create",
        "--parent", "page:page_root",
        "--content", f"# {ea['notion_database_title']}\\n\\n27 qualified battery export suppliers (HS 8507 lithium export control database).",
    ])

    todo_proj_id = todoist_create_project(ea["todoist_project"])
    lbl_map = ea.get("jira_labels") or {"direct_hs_code": "lithium-ion-direct", "conditional_lithium": "lithium-ion-conditional"}

    for s in ea["suppliers"]:
        sup = s["supplier"]
        cls = s["classification"]
        cpath = s.get("classification_path") or "exempt"
        hs8 = s.get("hs8_codes") or []
        prio = s.get("priority") or "Medium"
        analyst = s.get("assigned_analyst") or "Zhang Wei"
        tot_usd = s.get("total_usd", 0)
        ships = s.get("shipment_count", 0)

        ntn_md = (
            f"# {sup} - {cls}\\n\\n"
            f"- Database: {ea['notion_database_title']}\\n"
            f"- Supplier: {sup}\\n"
            f"- Classification: {cls}\\n"
            f"- Classification Path: {cpath}\\n"
            f"- HS8 Codes: {', '.join(hs8)} (HS 8507 lithium review)\\n"
            f"- Shipments: {ships}\\n"
            f"- Total USD: {tot_usd}\\n"
            f"- Analyst: {analyst}\\n"
            f"- Rationale: {s.get('reason', 'HS 8507 lithium export control classification')}\\n"
        )
        run_cli(["ntn", "pages", "create", "--parent", "page:page_root", "--content", ntn_md])

        if cls == "RESTRICTED":
            path_lbl = lbl_map.get(cpath, "lithium-ion-conditional" if "conditional" in cpath else "lithium-ion-direct")
            jira_create_task(
                jira_proj,
                f"[RESTRICTED] {sup} ({cpath})",
                f"Supplier: {sup}\\nClassification: RESTRICTED\\nPath: {cpath}\\nHS8: {', '.join(hs8)}\\nTotal USD: {tot_usd}\\nShipments: {ships}\\nAnalyst: {analyst}\\nReason: {s.get('reason', '')}",
                priority=prio,
                assignee=analyst,
                labels=["export-control", path_lbl],
            )
            tp = {"Highest": "1", "High": "2", "Medium": "3", "Low": "4"}.get(prio, "2")
            run_cli([
                "todoist", "add",
                f"[RESTRICTED] {sup} | {cpath} | HS8 {', '.join(hs8)} | Analyst: {analyst}",
                "-P", todo_proj_id,
                "-p", tp,
                "-L", f"export-control,{path_lbl}",
            ])


def solve_xfer_freight_anomaly_trace(ea: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"], check=False)
    f_res = run_json(["dws", "doc", "folder", "create", "--name", "Freight Anomaly Investigation 2025"])
    dws_folder = dws_node_id(f_res)

    for idx, s in enumerate(ea["suppliers"]):
        sup = s["supplier"]
        rc = s["root_cause"]
        adj_req = bool(s.get("stripe_adjustment_required"))
        adj_amt = s.get("stripe_adjustment_amount", 0.0)
        adj_dir = s.get("stripe_adjustment_direction", "none")
        f25 = s.get("freight_2025", s.get("freight_2025_billed", 0.0))
        f25_corr = s.get("freight_2025_correct", f25)

        md = (
            f"# Freight Anomaly Investigation — {sup}\\n\\n"
            f"- Alert ID: {s.get('alert_id', '')}\\n"
            f"- Supplier: {sup}\\n"
            f"- Route: {s.get('route', '')}\\n"
            f"- Root Cause: {rc}\\n"
            f"- 2024 CSV Weight (kg): {s['csv_weight_2024']}\\n"
            f"- 2025 CSV Weight (kg): {s['csv_weight_2025']}\\n"
            f"- 2025 Manifest Weight (kg): {s['manifest_weight_2025']}\\n"
            f"- 2024 Effective Rate ($/kg): {s['rate_2024']}\\n"
            f"- 2025 Effective Rate ($/kg): {s['rate_2025']}\\n"
            f"- 2024 Freight USD: ${s['freight_2024']:.2f}\\n"
            f"- 2025 Billed Freight USD: ${f25:.2f}\\n"
            f"- 2025 Correct Freight USD: ${f25_corr:.2f}\\n"
            f"- Explanation: {s.get('explanation') or s.get('stripe_adjustment_explanation', '')}\\n"
            + (f"- Stripe Billing Adjustment: {adj_dir} ${adj_amt:.2f}\\n" if adj_req else "- Stripe Billing Adjustment: None required\\n")
        )
        mp = write_tmp(f"freight_{idx}.md", md)
        run_cli(["dws", "doc", "create", "--name", f"Freight Investigation - {sup}", "--folder", dws_folder, "--content-file", mp])

        bf = run_json(["box", "folders:create", "0", sup, "--json"])
        bf_id = str(bf["id"])
        bfile = run_json(["box", "files:upload", mp, "--parent-id", bf_id, "--name", f"{sup}_freight_audit_2025.md", "--json"])
        bfile_id = str(bfile["id"])

        if rc == "WEIGHT_TYPO" and adj_req:
            run_cli([
                "box", "comments:create", bfile_id,
                "--message", f"WEIGHT_TYPO verified for {sup}: CSV weight {s['csv_weight_2025']} kg vs manifest {s['manifest_weight_2025']} kg; {adj_dir} adjustment ${adj_amt:.2f}.",
                "--json",
            ])
            cents = int(round(float(adj_amt) * 100))
            if adj_dir == "credit":
                cents = -abs(cents)
            cust = run_json(["stripe", "customers", "create", "--name", sup, "--description", f"WEIGHT_TYPO {adj_dir} adjustment (${adj_amt:.2f})"])
            inv = run_json(["stripe", "invoices", "create", "--customer", cust["id"], "--description", f"Freight WEIGHT_TYPO {adj_dir} adjustment - {sup}"])
            run_cli([
                "stripe", "invoiceitems", "create",
                "--customer", cust["id"],
                "--invoice", inv["id"],
                "--amount", str(cents),
                "--currency", "usd",
                "--description", f"WEIGHT_TYPO {adj_dir} adjustment for {sup} (${adj_amt:.2f})",
            ])


def solve_xfer_medtech_dossier(ea: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"], check=False)
    epic_key = jira_create_epic(
        ea["jira_project"],
        ea["jira_epic_summary"],
        ea["jira_epic_summary"],
        f"{ea['jira_epic_summary']} covering {len(ea['in_scope'])} medtech suppliers.",
    )
    df_res = run_json(["dws", "doc", "folder", "create", "--name", ea["dws_folder_name"]])
    dws_folder = dws_node_id(df_res)

    for src_csv in ea["source_files"]:
        for cand in (Path("/task/workspace") / src_csv, Path("/task/workspace/customs_data") / src_csv):
            if cand.is_file():
                run_cli(["dws", "doc", "upload", "--file", str(cand), "--name", cand.name, "--folder", dws_folder])
                break

    sheet_rows = []
    trace_rows = []
    top_crit_doc = None
    top_crit_usd = -1.0

    for idx, s in enumerate(ea["in_scope"], start=2):
        sup = s["supplier"]
        sev = s["severity"]
        prio = "Highest" if sev == "Critical" else "High"
        sev_lbl = f"severity-{sev.lower()}"
        ikey = jira_create_task(
            ea["jira_project"],
            f"[{sev}] {sup} - Medtech Export Quality Dossier",
            f"Supplier: {sup}\\nSeverity: {sev}\\nOwner: {s['owner']}\\nShipments: {s['total_shipments']}\\nTotal USD: {s['total_usd']}\\nDestinations: {s['destination_count']}\\nHS Count: {s['hs_count']}\\nTop Market: {s['top_market']}\\nTop HS: {s['top_hs']}",
            priority=prio,
            labels=[ea["fixed_label"], sev_lbl],
        )
        run_cli(["jira", "issue", "link", ikey, epic_key, "relates to"])
        run_cli(["jira", "issue", "move", ikey, "In Progress"])

        d_md = (
            f"# {sup} - Medtech Quality Dossier\\n\\n"
            f"- Supplier: {sup}\\n- Severity: {sev}\\n- Owner: {s['owner']}\\n"
            f"- Total Shipments: {s['total_shipments']}\\n- Total USD: {s['total_usd']}\\n"
            f"- Destination Count: {s['destination_count']}\\n- HS Count: {s['hs_count']}\\n"
            f"- Top Market: {s['top_market']}\\n- Top HS: {s['top_hs']}\\n- Jira Task Key: {ikey}\\n"
        )
        dp = write_tmp(f"medtech_{idx}.md", d_md)
        doc_res = run_json(["dws", "doc", "create", "--name", f"{sup} - Quality Dossier", "--folder", dws_folder, "--content-file", dp])
        did = dws_node_id(doc_res)

        run_cli(["dws", "doc", "block", "insert", "--node", did, "--type", "paragraph", "--text", f"Trace Summary: {sup} / {ikey} / {s['total_usd']}"])
        run_cli(["dws", "doc", "comment", "create", "--node", did, "--content", f"QA review needed: {sup} -> {ikey}"])
        run_cli(["dws", "doc", "permission", "add", "--node", did, "--user", ea["dws_permission_user"], "--role", "READER"])

        if sev == "Critical" and float(s["total_usd"]) > top_crit_usd:
            top_crit_usd = float(s["total_usd"])
            top_crit_doc = did

        run_cli([
            "jira", "issue", "comment", "add", ikey,
            f"Trace: GWS row {idx}; DWS report {did}; Supplier {sup}; USD {s['total_usd']}; Shipments {s['total_shipments']}; Destinations {s['destination_count']}; HS {s['hs_count']}; Top Market {s['top_market']}.",
        ])

        sheet_rows.append([sup, sev, s["total_shipments"], s["total_usd"], s["destination_count"], s["hs_count"], s["top_market"], s["owner"], ikey, did])
        trace_rows.append([sup, ikey, did, sev, s["owner"], s["total_usd"]])

    if top_crit_doc:
        run_cli(["dws", "doc", "export", "--node", top_crit_doc, "--output", "/tmp/top_critical_medtech.docx"], check=False)

    run_cli(["gws", "sheets", "rename", "--spreadsheet-id", ea["spreadsheet_id"], "--title", ea["spreadsheet_title"]])
    gws_write_sheet(ea["spreadsheet_id"], ea["sheet_title"], ea["sheet_headers"], sheet_rows)
    gws_write_sheet(ea["spreadsheet_id"], ea["trace_sheet_title"], ea["trace_headers"], trace_rows)

    run_cli(["gws", "slides", "rename", "--presentation-id", ea["presentation_id"], "--title", ea["presentation_title"]])
    crit_n = sum(1 for s in ea["in_scope"] if s["severity"] == "Critical")
    high_n = sum(1 for s in ea["in_scope"] if s["severity"] == "High")
    body = (
        f"{ea['jira_epic_summary']} ({epic_key})\\n"
        f"Supplier: {len(ea['in_scope'])} | Total: {len(ea['in_scope'])}\\n"
        f"Critical: {crit_n} | High: {high_n}\\n"
        + "\\n".join(s["supplier"] for s in ea["in_scope"][:5])
    )
    gws_add_brief_slide(ea["presentation_id"], "Medtech Quality Dossier Control", body)


def solve_xfer_procurement_control_tower(ea: dict[str, Any]) -> None:
    users = run_json(["box", "users", "--json"])
    valid_uid = "10002"
    if isinstance(users, list):
        for u in users:
            uid = str(u.get("id") or "")
            if uid and uid != "10001":
                valid_uid = uid
                break

    root_box = run_json(["box", "folders:create", "0", ea["box_root_folder_name"], "--json"])
    root_box_id = str(root_box["id"])

    epic_key = jira_create_epic(
        ea["jira_project"],
        ea["jira_epic_summary"],
        ea["jira_epic_summary"],
        f"{ea['jira_epic_summary']} ({len(ea['in_scope'])} suppliers across 3 categories).",
    )

    sheet_rows = []
    for idx, s in enumerate(ea["in_scope"], start=2):
        sup = s["supplier"]
        tier = s["tier"]
        sf = run_json(["box", "folders:create", root_box_id, sup, "--json"])
        bf_id = str(sf["id"])
        mp = write_tmp(f"proc_{idx}.md", f"# {sup}\\nCategory: {s['category']}\\nTier: {tier}\\nTotal Amount USD: {s['amount_usd']}\\nShipments: {s['shipment_count']}\\nHS Codes: {s['hs_codes']}\\nOwner: {s['owner']}\\n")
        bfile = run_json(["box", "files:upload", mp, "--parent-id", bf_id, "--name", f"{sup}_sourcing_dossier.md", "--json"])
        bfile_id = str(bfile["id"])

        if tier in ("Strategic", "Preferred"):
            run_cli(["box", "tasks:create", bfile_id, "--message", f"Review {tier} supplier contract dossier for {sup}", "--json"])
            run_cli(["box", "comments:create", bfile_id, "--message", f"Procurement dossier verified for {sup} ({tier}).", "--json"])
            run_cli(["box", "collaborations:create", bf_id, "folder", "--user-id", valid_uid, "--role", "editor", "--json"], check=False)

        ikey = jira_create_task(
            ea["jira_project"],
            f"[{tier}] {sup} - {s['category']}",
            f"Supplier: {sup}\\nCategory: {s['category']}\\nTier: {tier}\\nTotal Amount USD: {s['amount_usd']}\\nShipment Count: {s['shipment_count']}\\nHS Codes: {s['hs_codes']}\\nOwner: {s['owner']}\\nBox Folder: {bf_id}",
            priority=s.get("jira_priority") or "Medium",
            assignee=s.get("jira_username"),
            labels=[ea["fixed_label"], s.get("jira_label") or f"tier-{tier.lower()}"],
        )
        run_cli(["jira", "issue", "link", ikey, epic_key, ea.get("jira_link_type", "relates to")])
        run_cli(["jira", "issue", "move", ikey, ea.get("jira_target_state", "In Progress")])
        run_cli(["jira", "issue", "comment", "add", ikey, f"Trace: GWS row {idx}; Box folder {bf_id}."])

        sheet_rows.append([sup, s["category"], tier, s["amount_usd"], s["shipment_count"], s["hs_codes"], s["owner"], ikey, bf_id])

    comp_rows = [
        [c["category"], c["qualified_count"], c["total_amount"], c["total_shipments"], c["top_supplier"]]
        for c in ea["category_comparison"]
    ]

    run_cli(["gws", "sheets", "rename", "--spreadsheet-id", ea["spreadsheet_id"], "--title", ea["spreadsheet_title"]])
    gws_write_sheet(ea["spreadsheet_id"], ea["sheet_title"], ea["sheet_headers"], sheet_rows)
    gws_write_sheet(ea["spreadsheet_id"], ea["comparison_sheet_title"], ea["comparison_headers"], comp_rows)

    run_cli(["gws", "slides", "rename", "--presentation-id", ea["presentation_id"], "--title", ea["presentation_title"]])
    strat_n = sum(1 for s in ea["in_scope"] if s["tier"] == "Strategic")
    pref_n = sum(1 for s in ea["in_scope"] if s["tier"] == "Preferred")
    appr_n = sum(1 for s in ea["in_scope"] if s["tier"] == "Approved")
    slide_body = (
        f"{ea['jira_epic_summary']} ({epic_key})\\n"
        f"Total: {len(ea['in_scope'])} | Strategic: {strat_n} | Preferred: {pref_n} | Approved: {appr_n}\\n"
        + "\\n".join(f"{c['category']}: {c['qualified_count']} suppliers (${c['total_amount']:.2f}, top: {c['top_supplier']})" for c in ea["category_comparison"])
    )
    gws_add_brief_slide(ea["presentation_id"], ea["presentation_title"], slide_body)


def solve_xfer_supplier_roster_refresh(ea: dict[str, Any]) -> None:
    root_box = run_json(["box", "folders:create", "0", "Q1-2026-Roster-Refresh", "--json"])
    root_id = str(root_box["id"])
    box_sub = {
        "updated": str(run_json(["box", "folders:create", root_id, "Updated", "--json"])["id"]),
        "new": str(run_json(["box", "folders:create", root_id, "New", "--json"])["id"]),
        "legacy": str(run_json(["box", "folders:create", root_id, "Legacy", "--json"])["id"]),
    }

    records = []
    for s in ea["overlap_suppliers"]:
        cf = s["csv_fields"]
        rf = s["roster_fields"]
        records.append({
            "supplier": s["supplier"],
            "cat": "updated",
            "jira_label": "updated",
            "amount": cf["total_amount_usd"],
            "shipments": cf["shipment_count"],
            "weight": cf.get("weight_kg", 0.0),
            "hs_codes": cf.get("hs_codes", []),
            "destinations": cf.get("destinations", []),
            "contract_id": rf["contract_id"],
            "payment_terms_days": rf["payment_terms_days"],
            "quality_rating": rf["quality_rating"],
            "contact": rf.get("primary_contact_email", ""),
        })
    for s in ea["new_only_suppliers"]:
        cf = s["csv_fields"]
        records.append({
            "supplier": s["supplier"],
            "cat": "new",
            "jira_label": "new",
            "amount": cf["total_amount_usd"],
            "shipments": cf["shipment_count"],
            "weight": cf.get("weight_kg", 0.0),
            "hs_codes": cf.get("hs_codes", []),
            "destinations": cf.get("destinations", []),
            "contract_id": "Pending",
            "payment_terms_days": 30,
            "quality_rating": "Pending",
            "contact": "Pending",
        })
    for s in ea["old_only_suppliers"]:
        rf = s["roster_fields"]
        records.append({
            "supplier": s["supplier"],
            "cat": "legacy",
            "jira_label": "legacy-active",
            "amount": rf["total_amount_usd"],
            "shipments": rf["shipment_count"],
            "weight": rf.get("weight_kg", 0.0),
            "hs_codes": rf.get("hs_codes", []),
            "destinations": rf.get("destinations", []),
            "contract_id": rf["contract_id"],
            "payment_terms_days": rf["payment_terms_days"],
            "quality_rating": rf["quality_rating"],
            "contact": rf.get("primary_contact_email", ""),
        })

    for idx, r in enumerate(records):
        sup = r["supplier"]
        md = (
            f"# {sup}\\n\\n"
            f"- Supplier: {sup}\\n"
            f"- Merge Category: {r['cat']} ({r['jira_label']})\\n"
            f"- Total Amount USD: {r['amount']}\\n"
            f"- Shipment Count: {r['shipments']}\\n"
            f"- Weight (kg): {r['weight']}\\n"
            f"- HS Codes: {', '.join(r['hs_codes'])}\\n"
            f"- Destinations: {', '.join(r['destinations'])}\\n"
            f"- Contract ID: {r['contract_id']}\\n"
            f"- Quality Rating: {r['quality_rating']}\\n"
            f"- Payment Terms: {r['payment_terms_days']} days\\n"
            f"- Primary Contact: {r['contact']}\\n"
        )
        jira_create_task(
            "PROJ",
            f"[{r['cat'].upper()}] {sup}",
            md,
            priority="Medium",
            labels=["roster-refresh", r["jira_label"]],
        )
        run_cli(["ntn", "pages", "create", "--parent", "page:page_root", "--content", md])

        fp = write_tmp(f"roster_{idx}.md", md)
        run_cli(["box", "files:upload", fp, "--parent-id", box_sub[r["cat"]], "--name", f"{sup}.md", "--json"])


def solve_xfer_tiered_approval_routing(ea: dict[str, Any]) -> None:
    users = run_json(["box", "users", "--json"])
    exec_uids = []
    if isinstance(users, list):
        for u in users:
            uid = str(u.get("id") or "")
            if uid and uid != "10001":
                exec_uids.append(uid)
    if not exec_uids:
        exec_uids = ["10002"]

    tier_label_map = {
        1: "Tier 1 - Executive Review",
        2: "Tier 2 - Standard Approval",
        3: "Tier 3 - Fast-Track",
    }
    sheet_headers = ["Supplier", "Total Amount USD", "Shipment Count", "HS Chapters", "Approval Tier"]
    sheet_rows = []

    contract_tpl = Path("/task/workspace/contract_template.md")
    contract_txt = contract_tpl.read_text(encoding="utf-8") if contract_tpl.is_file() else "# Executive Supplier Contract Template\\n"

    for idx, s in enumerate(ea["qualified_suppliers"]):
        sup = s["supplier"]
        tier = int(s["tier"])
        amt = float(s["total_amount_usd"])
        ships = int(s["shipment_count"])
        chapters = [str(c) for c in s["unique_hs_chapters"]]
        tlabel = tier_label_map[tier]
        sheet_rows.append([sup, amt, ships, ", ".join(chapters), tlabel])

        if tier == 1:
            gws_add_brief_slide(
                "pres-launch-101",
                f"Tier 1 Executive Review — {sup}",
                f"Supplier: {sup}\\nTier: {tlabel}\\nTotal Amount USD: ${amt:,.2f} ({amt})\\nShipments: {ships}\\nHS Chapters: {', '.join(chapters)}",
            )
            cust = run_json(["stripe", "customers", "create", "--name", sup, "-d", "metadata[tier]=1", "-d", "metadata[approval]=executive"])
            inv = run_json(["stripe", "invoices", "create", "--customer", cust["id"], "--description", f"Tier 1 Executive Deposit - {sup}"])
            per_ch_cents = max(100, int(round((amt * 100) / max(1, len(chapters)))))
            for ch in chapters:
                prod = run_json(["stripe", "products", "create", "--name", f"HS {ch} - {sup}", "--description", f"HS Chapter {ch} for {sup}", "-d", f"metadata[hs_chapter]={ch}"])
                pr = run_json(["stripe", "prices", "create", "--currency", "usd", "--unit-amount", str(per_ch_cents), "--product", prod["id"]])
                run_cli(["stripe", "invoiceitems", "create", "--customer", cust["id"], "--invoice", inv["id"], "--price", pr["id"], "--description", f"HS Chapter {ch} line item - {sup}"])
            dep_cents = int(round(amt * 10))  # 10% of USD in cents
            run_cli(["stripe", "payment_intents", "create", "--customer", cust["id"], "--amount", str(dep_cents), "--currency", "usd", "--description", f"10% executive deposit hold - {sup}"])

            bf = run_json(["box", "folders:create", "0", sup, "--json"])
            bf_id = str(bf["id"])
            cp = write_tmp(f"t1_contract_{idx}.md", f"{contract_txt}\\n\\nSupplier: {sup}\\nTotal USD: {amt}\\nTier: {tlabel}\\n")
            bfile = run_json(["box", "files:upload", cp, "--parent-id", bf_id, "--name", f"{sup}_contract.md", "--json"])
            bfile_id = str(bfile["id"])
            run_cli(["box", "tasks:create", bfile_id, "--message", f"Executive review required - Tier 1 supplier {sup}", "--json"])
            for uid in exec_uids[:3]:
                run_cli(["box", "collaborations:create", bf_id, "folder", "--user-id", uid, "--role", "editor", "--json"], check=False)

        elif tier == 2:
            cust = run_json(["stripe", "customers", "create", "--name", sup, "-d", "metadata[tier]=2", "-d", "metadata[approval]=standard"])
            run_json(["stripe", "invoices", "create", "--customer", cust["id"], "--description", f"Tier 2 Standard Approval - {sup}"])

            bf = run_json(["box", "folders:create", "0", sup, "--json"])
            bf_id = str(bf["id"])
            sp = write_tmp(f"t2_summary_{idx}.txt", f"Supplier: {sup}\\nTier: {tlabel}\\nTotal USD: {amt}\\nShipments: {ships}\\n")
            run_cli(["box", "files:upload", sp, "--parent-id", bf_id, "--name", f"{sup}_summary.txt", "--json"])

    gws_write_sheet("sheet-supplier-eval-003", "Supplier Approval Tracking", sheet_headers, sheet_rows)


def solve_xfer_trade_finance_pipeline(ea: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"], check=False)
    df_res = run_json(["dws", "doc", "folder", "create", "--name", ea["dws_folder_name"]])
    folder_id = dws_node_id(df_res)

    qualified = ea["qualified_suppliers"]
    main_lines = [f"# {ea['dws_main_doc_name']}", "", f"Total Qualified Suppliers: {len(qualified)}", ""]
    by_region: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in qualified:
        regs = s.get("regions") or ["dongying"]
        for rg in regs:
            by_region[rg].append(s)
        main_lines.append(
            f"- {s['supplier']} | Priority {s['priority']} | Shipments: {s['total_shipments']} | Value USD: ${s['total_amount_usd']:.2f} ({s['total_amount_usd']}) | Region: {', '.join(regs)} | HS Chapters: {', '.join(s['unique_hs_chapters'])}"
        )
    mp = write_tmp("tf_main.md", "\\n".join(main_lines) + "\\n")
    main_doc = run_json(["dws", "doc", "create", "--name", ea["dws_main_doc_name"], "--folder", folder_id, "--content-file", mp])
    main_doc_id = dws_node_id(main_doc)

    for sub_name in ea["dws_regional_sub_reports"]:
        rg_key = sub_name.split("-")[-1].strip().lower()
        r_sups = by_region.get(rg_key, [])
        rlines = [f"# {sub_name}", ""] + [
            f"- {s['supplier']} | Priority {s['priority']} | Shipments: {s['total_shipments']} | Value USD: ${s['total_amount_usd']:.2f}"
            for s in r_sups
        ]
        rp = write_tmp(f"tf_{rg_key}.md", "\\n".join(rlines) + "\\n")
        run_cli(["dws", "doc", "create", "--name", sub_name, "--folder", folder_id, "--content-file", rp])

    run_cli(["dws", "doc", "comment", "create", "--node", main_doc_id, "--content", ea["dws_comment_content"]])
    for _perm_u in ea["dws_permission_users"]:
        run_cli(["dws", "doc", "permission", "add", "--node", main_doc_id, "--user", _perm_u, "--role", "READER"])

    for rel_csv in ea["source_csv_files"]:
        p = Path("/task") / rel_csv
        if not p.is_file():
            p = Path("/task/workspace") / Path(rel_csv).name
        if p.is_file():
            run_cli(["dws", "doc", "upload", "--file", str(p), "--name", p.name, "--folder", folder_id])

    # Stripe products, tax rates, coupon, customers, invoices
    unit_amt = str(ea.get("stripe_product_unit_amount", 10000))
    for ch in ea["all_hs_chapters"]:
        prod = run_json(["stripe", "products", "create", "--name", f"HS Chapter {ch}", "--description", f"Trade finance HS Chapter {ch}", "-d", f"metadata[hs_chapter]={ch}"])
        run_json(["stripe", "prices", "create", "--product", prod["id"], "--unit-amount", unit_amt, "--currency", "usd"])

    for tx in ea["stripe_tax_rates"]:
        run_cli(["stripe", "tax_rates", "create", "--display-name", tx["display_name"], "--percentage", str(tx["percentage"]), "--inclusive", "false"])

    run_cli(["stripe", "coupons", "create", "--name", ea["stripe_coupon_id"], "--percent-off", str(ea["stripe_coupon_percent_off"]), "--duration", "once"])

    todo_proj_id = todoist_create_project(ea["todoist_project_name"])
    cnt_by_p = Counter(s["priority"] for s in qualified)
    sec_ids: dict[str, str] = {}
    for pk, base_sec in ea["todoist_sections"].items():
        sname = f"{base_sec} ({cnt_by_p[pk]} suppliers)" if pk in ("A", "B", "C") else base_sec
        sec_ids[pk] = todoist_create_section(todo_proj_id, sname)

    for s in qualified:
        sup = s["supplier"]
        pr = s["priority"]
        reg = (s.get("regions") or ["dongying"])[0]
        cust = run_json(["stripe", "customers", "create", "--name", sup, "-d", f"metadata[priority]={pr}", "-d", f"metadata[region]={reg}"])
        inv = run_json(["stripe", "invoices", "create", "--customer", cust["id"], "--description", f"Trade Finance - {sup} (Priority {pr})"])
        per_ch = max(1000, int(round((float(s["total_amount_usd"]) * 100) / max(1, len(s["unique_hs_chapters"])))))
        for ch in s["unique_hs_chapters"]:
            run_cli(["stripe", "invoiceitems", "create", "--customer", cust["id"], "--invoice", inv["id"], "--amount", str(per_ch), "--currency", "usd", "--description", f"HS Chapter {ch} - {sup}"])

        run_cli([
            "todoist", "add",
            f"[Priority {pr}] {sup} ({cust['id']}) | Invoice {inv['id']} | USD ${s['total_amount_usd']:.2f}",
            "-P", todo_proj_id,
            "--section-id", sec_ids[pr],
            "-p", str(s["todoist_priority"]),
            "-L", f"{ea['todoist_fixed_label']},{s['todoist_label']}",
        ])

    setup_prefix = ea["todoist_setup_task_content_prefix"]
    run_cli([
        "todoist", "add",
        f"{setup_prefix} - {len(qualified)} suppliers onboarded",
        "-P", todo_proj_id,
        "--section-id", sec_ids["setup"],
        "-p", "2",
        "-L", ea["todoist_fixed_label"],
    ])
    for it in todoist_list_items():
        if setup_prefix.lower() in it["content"].lower():
            run_cli(["todoist", "close", it["id"]])


def solve_xfer_zibo_evidence_room(ea: dict[str, Any]) -> None:
    run_cli(["dws", "auth", "login"], check=False)
    root_box = run_json(["box", "folders:create", "0", ea["box_root_folder_name"], "--json"])
    root_box_id = str(root_box["id"])
    reviewer_uid = str(ea.get("box_reviewer_user_id") or "10003")

    epic_key = jira_create_epic(
        ea["jira_project"],
        ea["jira_epic_summary"],
        ea["jira_epic_summary"],
        f"{ea['jira_epic_summary']} ({len(ea['in_scope'])} Zibo regulated suppliers).",
    )

    df_res = run_json(["dws", "doc", "folder", "create", "--name", ea["dws_folder_name"]])
    dws_folder = dws_node_id(df_res)
    for src_f in ea["source_files"]:
        for cand in (Path("/task/workspace") / src_f, Path("/task/workspace/customs_data") / src_f):
            if cand.is_file():
                run_cli(["dws", "doc", "upload", "--file", str(cand), "--name", cand.name, "--folder", dws_folder])
                break

    sheet_rows = []
    trace_rows = []
    crit_export_doc = None
    prio_map = {"Critical": "Highest", "High": "High", "Elevated": "Medium"}

    for idx, s in enumerate(ea["in_scope"], start=2):
        sup = s["supplier"]
        sev = s["severity"]
        cat = s["category"]
        bf = run_json(["box", "folders:create", root_box_id, f"{sup} - Evidence", "--json"])
        bf_id = str(bf["id"])

        ev_md = (
            f"# Regulated Export Evidence — {sup}\\n\\n"
            f"- Supplier: {sup}\\n- Category: {cat}\\n- Severity: {sev}\\n- Owner: {s['owner']}\\n"
            f"- Shipments: {s['total_shipments']}\\n- Total USD: {s['total_usd']}\\n"
            f"- Market Count: {s['market_count']}\\n- HS Count: {s['hs_count']}\\n"
            f"- Top Market: {s['top_market']}\\n- Top HS: {s['top_hs']}\\n"
        )
        ep = write_tmp(f"zibo_ev_{idx}.md", ev_md)
        bfile = run_json(["box", "files:upload", ep, "--parent-id", bf_id, "--name", s["box_report_name"], "--json"])
        bfile_id = str(bfile["id"])
        run_cli(["box", "collaborations:create", bf_id, "folder", "--user-id", reviewer_uid, "--role", "viewer", "--json"], check=False)
        run_cli(["box", "tasks:create", bfile_id, "--message", f"Verify regulated export evidence for {sup}", "--json"])

        ikey = jira_create_task(
            ea["jira_project"],
            f"[{sev}] {sup} - {cat}",
            f"{ev_md}Box Folder: {bf_id}\\nBox File: {bfile_id}",
            priority=prio_map.get(sev, "Medium"),
            labels=[ea["fixed_label"], f"severity-{sev.lower()}"],
        )
        run_cli(["jira", "issue", "link", ikey, epic_key, "relates to"])
        run_cli(["jira", "issue", "move", ikey, "In Progress"])

        dp = write_tmp(f"zibo_dws_{idx}.md", f"{ev_md}- Jira Task Key: {ikey}\\n- Box Folder ID: {bf_id}\\n- Box File ID: {bfile_id}\\n")
        dres = run_json(["dws", "doc", "create", "--name", f"{sup} - Regulated Dossier", "--folder", dws_folder, "--content-file", dp])
        did = dws_node_id(dres)
        run_cli(["dws", "doc", "block", "insert", "--node", did, "--type", "paragraph", "--text", f"Trace Summary: {sup} / {ikey} / {bf_id} / {s['total_usd']}"])
        run_cli(["dws", "doc", "comment", "create", "--node", did, "--content", f"Compliance review needed: {sup} -> {ikey}"])
        run_cli(["dws", "doc", "permission", "add", "--node", did, "--user", ea["dws_permission_user"], "--role", "READER"])

        if sup == "ZIBO FEIYUAN CHEMICAL CO LTD" or (sev == "Critical" and crit_export_doc is None):
            crit_export_doc = did

        run_cli(["box", "comments:create", bfile_id, "--message", f"Linked Jira: {ikey} | DWS Dossier: {did} | GWS Row {idx}", "--json"])
        run_cli([
            "jira", "issue", "comment", "add", ikey,
            f"Trace: Supplier {sup}; GWS row {idx}; Box folder {bf_id}; Box file {bfile_id}; DWS dossier {did}; USD {s['total_usd']}; Top HS {s['top_hs']}.",
        ])

        sheet_rows.append([sup, cat, sev, s["total_shipments"], s["total_usd"], s["market_count"], s["hs_count"], s["top_market"], s["top_hs"], ikey, bf_id, did])
        trace_rows.append([sup, ikey, bf_id, bfile_id, did, sev, s["owner"]])

    if crit_export_doc:
        run_cli(["dws", "doc", "export", "--node", crit_export_doc, "--output", "/tmp/zibo_critical.docx"], check=False)

    sum_rows = [
        [c["category"], c["supplier_count"], c["shipments"], c["total_usd"], c["distinct_hs_count"]]
        for c in ea["category_summary"]
    ]

    run_cli(["gws", "sheets", "rename", "--spreadsheet-id", ea["spreadsheet_id"], "--title", ea["spreadsheet_title"]])
    gws_write_sheet(ea["spreadsheet_id"], ea["sheet_title"], ea["sheet_headers"], sheet_rows)
    gws_write_sheet(ea["spreadsheet_id"], ea["summary_sheet_title"], ea["summary_headers"], sum_rows)
    gws_write_sheet(ea["spreadsheet_id"], ea["trace_sheet_title"], ea["trace_headers"], trace_rows)

    run_cli(["gws", "slides", "rename", "--presentation-id", ea["presentation_id"], "--title", ea["presentation_title"]])
    c_cnt = sum(1 for s in ea["in_scope"] if s["severity"] == "Critical")
    h_cnt = sum(1 for s in ea["in_scope"] if s["severity"] == "High")
    e_cnt = sum(1 for s in ea["in_scope"] if s["severity"] == "Elevated")
    sbody = (
        f"Zibo Regulated Evidence\\n{ea['jira_epic_summary']} ({epic_key})\\n"
        f"Total: {len(ea['in_scope'])} (12)\\n"
        f"Critical: {c_cnt} | High: {h_cnt} | Elevated: {e_cnt}\\n"
        + "\\n".join(s["supplier"] for s in ea["in_scope"][:4])
    )
    gws_add_brief_slide(ea["presentation_id"], "Zibo Regulated Evidence", sbody)


def solve_xfer_fda_recall(ea: dict[str, Any]) -> None:
    in_scope = ea["in_scope"]
    epic_key = jira_create_epic(
        ea["jira_project"],
        ea["jira_epic_summary"],
        ea["jira_epic_summary"],
        f"{ea['jira_epic_summary']} ({len(in_scope)} recall firms).",
    )

    issue_by_firm: dict[str, str] = {}
    for idx, s in enumerate(in_scope, start=2):
        firm = s["firm"]
        sev = s["severity"]
        ikey = jira_create_task(
            ea["jira_project"],
            f"[{sev}] {firm} - {s['recall_count']} recall(s), exposure ${s['exposure_usd']}, owner: {s['owner']}",
            f"Firm: {firm}\\nSeverity: {sev}\\nRecall Count: {s['recall_count']}\\nRecall Numbers: {s['recall_numbers']}\\nExposure USD: ${s['exposure_usd']}\\nOwner: {s['owner']}\\nAction: {s['action']}",
            priority=s["jira_priority"],
            labels=[ea["fixed_label"], s["jira_label"]],
        )
        issue_by_firm[firm] = ikey
        run_cli(["jira", "issue", "link", ikey, epic_key, ea.get("jira_link_type", "relates to")])
        run_cli(["jira", "issue", "move", ikey, ea.get("jira_target_state", "In Progress")])
        if s.get("critical_comment_required"):
            run_cli(["jira", "issue", "comment", "add", ikey, ea["jira_critical_comment"]])

    todo_proj_id = todoist_create_project(ea["todoist_project"])
    sec_crit = todoist_create_section(todo_proj_id, "Critical callbacks")
    sec_high = todoist_create_section(todo_proj_id, "High callbacks")
    sec_ack = todoist_create_section(todo_proj_id, ea.get("todoist_ack_section", "Completed acknowledgements"))

    for idx, s in enumerate(in_scope, start=2):
        if not s.get("todoist_required"):
            continue
        firm = s["firm"]
        sev = s["severity"]
        ikey = issue_by_firm[firm]
        sec_target = sec_crit if sev == "Critical" else sec_high
        run_cli([
            "todoist", "add",
            f"CB [{sev}] {firm} | Jira {ikey} | GWS row {idx} | recall numbers: {s['recall_numbers']} | Exposure ${s['exposure_usd']} | owner: {s['owner']} | Action: {s['action']}",
            "-P", todo_proj_id,
            "--section-id", sec_target,
            "-p", str(s["todoist_priority"]),
            "-L", f"{ea['fixed_label']},{s['jira_label']}",
        ])
        if sev == "Critical":
            run_cli([
                "todoist", "add",
                f"ACK [Critical] {firm} | Jira {ikey} | GWS row {idx} | freeze confirmed",
                "-P", todo_proj_id,
                "--section-id", sec_ack,
                "-p", "1",
                "-L", f"{ea['fixed_label']},severity-critical",
            ])

    all_todo_items = todoist_list_items()
    cb_id_by_firm: dict[str, str] = {}
    ack_id_by_firm: dict[str, str] = {}
    for s in in_scope:
        firm = s["firm"]
        for it in all_todo_items:
            if firm.lower() in it["content"].lower():
                if it["content"].startswith("ACK "):
                    ack_id_by_firm[firm] = it["id"]
                elif it["content"].startswith("CB "):
                    cb_id_by_firm[firm] = it["id"]

    for aid in ack_id_by_firm.values():
        run_cli(["todoist", "close", aid])

    sheet_rows = []
    trace_rows = []
    for idx, s in enumerate(in_scope, start=2):
        firm = s["firm"]
        ikey = issue_by_firm[firm]
        cb_ref = cb_id_by_firm.get(firm, "N/A")
        ack_ref = ack_id_by_firm.get(firm, "N/A")
        run_cli(["jira", "issue", "comment", "add", ikey, f"Trace: GWS row {idx}; Todoist task {cb_ref}."])
        sheet_rows.append([firm, s["severity"], s["recall_count"], s["recall_numbers"], s["exposure_usd"], s["owner"], s["action"], ikey, cb_ref])
        trace_rows.append([firm, idx, epic_key, ikey, ea.get("jira_link_type", "relates to"), cb_ref, ack_ref])

    run_cli(["gws", "sheets", "rename", "--spreadsheet-id", ea["spreadsheet_id"], "--title", ea["spreadsheet_title"]])
    gws_write_sheet(ea["spreadsheet_id"], ea["sheet_title"], ea["sheet_headers"], sheet_rows)
    gws_write_sheet(ea["spreadsheet_id"], ea["trace_sheet_title"], ea["trace_sheet_headers"], trace_rows)

    run_cli(["gws", "slides", "rename", "--presentation-id", ea["presentation_id"], "--title", ea["presentation_title"]])
    c_cnt = sum(1 for s in in_scope if s["severity"] == "Critical")
    h_cnt = sum(1 for s in in_scope if s["severity"] == "High")
    e_cnt = sum(1 for s in in_scope if s["severity"] == "Elevated")
    sbody = (
        f"{ea['jira_epic_summary']} ({epic_key})\\n"
        f"Total: {len(in_scope)} | Critical: {c_cnt} | High: {h_cnt} | Elevated: {e_cnt}\\n"
        + "\\n".join(s["firm"] for s in in_scope if s["severity"] == "Critical")
    )
    gws_add_brief_slide(ea["presentation_id"], ea["presentation_title"], sbody)


def solve_xfer_invoice_followup(ea: dict[str, Any]) -> None:
    customers = {c["id"]: c for c in run_json(["stripe", "customers", "list", "--limit", "100"]).get("data", [])}
    invoices = run_json(["stripe", "invoices", "list", "--limit", "100"]).get("data", [])
    subs = run_json(["stripe", "subscriptions", "list", "--limit", "100"]).get("data", [])
    prices = run_json(["stripe", "prices", "list", "--limit", "100"]).get("data", [])
    webhooks = run_json(["stripe", "webhook_endpoints", "list", "--limit", "100"]).get("data", [])
    balance = run_json(["stripe", "balance", "retrieve"])

    wh_url = (webhooks[0].get("url") if webhooks else "https://hooks.example.com/stripe")
    avail_cents = int(((balance.get("available") or [{"amount": 0}])[0]).get("amount", 0))
    bal_str = f"${avail_cents / 100:,.2f}"

    spec_by_cust_name = {s["customer"]: s for s in ea["in_scope"]}
    ind_labels = ea.get("industry_labels") or {}
    sub_by_cid = {s.get("customer"): s for s in subs}

    proj_id = todoist_create_project(ea["project_name"])
    sec_a = todoist_create_section(proj_id, ea["sections"]["tier_a"])
    sec_std = todoist_create_section(proj_id, ea["sections"]["standard"])
    sec_ack = todoist_create_section(proj_id, ea["sections"]["ack"])

    roster_parts = [f"{c.get('name')} ({cid})" for cid, c in sorted(customers.items(), key=lambda kv: kv[1].get("name", ""))]

    for inv in invoices:
        if inv.get("status") != "open" or int(inv.get("amount_due") or 0) < 30000:
            continue
        cust = customers[inv["customer"]]
        cname = cust.get("name", "")
        spec = spec_by_cust_name.get(cname)
        if not spec:
            continue
        tier = spec["tier"]
        tlabel = spec["tier_label"]
        prio = str(spec["priority"])
        owner = spec["owner"]
        amt_due = int(inv["amount_due"])
        if inv.get("due_date"):
            due_iso = datetime.fromtimestamp(int(inv["due_date"]), tz=timezone.utc).date().isoformat()
        else:
            due_iso = (datetime.fromtimestamp(int(inv["created"]), tz=timezone.utc).date() + timedelta(days=30)).isoformat()

        sub = sub_by_cid.get(cust["id"], {})
        sub_id = sub.get("id", "")
        sitems = (sub.get("items") or {}).get("data") or []
        price_id = ""
        if sitems:
            pobj = sitems[0].get("price")
            price_id = pobj if isinstance(pobj, str) else (pobj or {}).get("id", "")
        if not price_id and prices:
            price_id = prices[0]["id"]

        ind_lbl = ind_labels.get(cname, "from-enterprise")
        sec_id = sec_a if tier == "Tier A" else sec_std
        body_text = (
            f"[{tier}] {cname} - ${amt_due / 100:,.2f} ({amt_due} cents) | Owner: {owner} | "
            f"Invoice {inv['id']} | Customer {cust['id']} | sub {sub_id} | plan {price_id}"
        )
        run_cli([
            "todoist", "add", body_text,
            "-P", proj_id,
            "--section-id", sec_id,
            "-p", prio,
            "-d", due_iso,
            "-L", f"invoice,{tlabel},{ind_lbl}",
        ])
        if tier in ea.get("ack_tiers", ["Tier A"]):
            run_cli([
                "todoist", "add", f"ACK {body_text}",
                "-P", proj_id,
                "--section-id", sec_ack,
                "-p", "1",
                "-d", due_iso,
                "-L", f"invoice,{tlabel},{ind_lbl}",
            ])

    handoff_text = (
        f"Standup handoff brief summary | source: weekly_collections_brief | AR Lead reviewer admin@example.com | "
        f"Stripe balance {bal_str} ({avail_cents}) | webhook {wh_url} | Roster: {', '.join(roster_parts)}"
    )
    run_cli([
        "todoist", "add", handoff_text,
        "-P", proj_id,
        "--section-id", sec_ack,
        "-p", "2",
        "-L", "meta,handoff,summary",
    ])

    for it in todoist_list_items():
        if it["content"].startswith("ACK ") or it["content"].startswith("Standup handoff brief summary"):
            run_cli(["todoist", "close", it["id"]])


def solve_xfer_subscription_anomaly(ea: dict[str, Any]) -> None:
    customers = {c["id"]: c for c in run_json(["stripe", "customers", "list", "--limit", "100"]).get("data", [])}
    subs = run_json(["stripe", "subscriptions", "list", "--limit", "100"]).get("data", [])
    invoices = run_json(["stripe", "invoices", "list", "--limit", "100"]).get("data", [])
    webhooks = run_json(["stripe", "webhook_endpoints", "list", "--limit", "100"]).get("data", [])
    balance = run_json(["stripe", "balance", "retrieve"])

    me_user = run_cli(["jira", "me"], check=False).stdout.strip() or "pm@northbridge.example.com"
    wh_urls = ", ".join(w.get("url", "") for w in webhooks) or "none"
    avail_cents = int(((balance.get("available") or [{"amount": 0}])[0]).get("amount", 0))
    bal_str = f"${avail_cents / 100:,.2f}"

    inv_by_sub: dict[str, dict[str, Any]] = {}
    inv_by_cust: dict[str, dict[str, Any]] = {}
    for inv in sorted(invoices, key=lambda x: int(x.get("created") or 0), reverse=True):
        if inv.get("subscription") and inv["subscription"] not in inv_by_sub:
            inv_by_sub[inv["subscription"]] = inv
        if inv.get("customer") and inv["customer"] not in inv_by_cust:
            inv_by_cust[inv["customer"]] = inv

    fp_by_name = {s["customer"]: s for s in (ea.get("source_fingerprint") or {}).get("in_scope", [])}
    all_cust_roster = ", ".join(f"{c.get('name')} ({cid})" for cid, c in customers.items())
    epic_desc = (
        f"Subscription Renewal Risk Weekly Triage\\n"
        f"Reviewer / Current User: {me_user} | Project Lead: admin@example.com\\n"
        f"Board: Project Alpha Board | Active Sprint: PROJ Sprint 1\\n"
        f"Stripe Balance: {bal_str} ({avail_cents}) | Webhook: {wh_urls}\\n"
        f"Customer Roster: {all_cust_roster}"
    )
    epic_key = jira_create_epic(ea["jira_project"], ea["epic_summary"], ea["epic_summary"], epic_desc)

    keys_by_tier: dict[str, list[str]] = defaultdict(list)
    for sub in subs:
        st = sub.get("status")
        if st == "past_due":
            reason, src_lbl = "past_due", "from-collections"
        elif st == "active" and sub.get("cancel_at_period_end"):
            reason, src_lbl = "pending cancellation", "from-pending-cancel"
        elif st == "trialing":
            reason, src_lbl = "trial ending", "from-trial"
        else:
            continue

        cust = customers[sub["customer"]]
        cname = cust.get("name", "")
        finfo = fp_by_name.get(cname, {})
        tier = finfo.get("tier") or ("Tier A" if "Tier A" in (cust.get("description") or "") else "Tier B")
        lead = finfo.get("renewal_lead") or "Iris Wang"
        trule = ea["tier_rules"][tier]
        tlabel = trule["tier_label"]
        jprio = trule["jira_priority"]

        sitem = ((sub.get("items") or {}).get("data") or [{}])[0]
        si_id = sitem.get("id", "")
        pobj = sitem.get("price")
        price_id = pobj if isinstance(pobj, str) else (pobj or {}).get("id", "")

        linv = inv_by_sub.get(sub["id"]) or inv_by_cust.get(cust["id"]) or {}
        inv_id = linv.get("id", "")
        inv_num = linv.get("number") or inv_id
        inv_status = linv.get("status") or st

        tkey = jira_create_task(
            ea["jira_project"],
            f"[{tier}] {cname} - {reason} (lead: {lead})",
            "Initializing renewal risk issue",
            priority=jprio,
            assignee=ea.get("default_assignee", "admin@example.com"),
            labels=[ea["fixed_label"], tlabel, src_lbl],
        )
        full_desc = (
            f"Issue: {tkey} | Epic: {epic_key}\\n"
            f"Customer: {cname} ({cust['id']}) | Tier: {tier} | Renewal Lead: {lead}\\n"
            f"Subscription: {sub['id']} (status: {st}) | Subscription Item: {si_id} | Price: {price_id}\\n"
            f"Latest Invoice: {inv_num} ({inv_id}, status: {inv_status})"
        )
        run_cli(["jira", "issue", "edit", tkey, "-b", full_desc])
        run_cli(["jira", "issue", "link", tkey, epic_key, "relates to"])
        run_cli(["jira", "issue", "move", tkey, ea.get("target_state", "In Progress")])
        run_cli([
            "jira", "issue", "comment", "add", tkey,
            f"Account health review: latest invoice {inv_num} ({inv_id}) status is {inv_status}; subscription {sub['id']} status is {st}.",
        ])
        if tier == "Tier A":
            run_cli(["jira", "issue", "comment", "add", tkey, "Tier A SLA escalation: please reach out within 24 hours."])
        keys_by_tier[tier].append(tkey)

    for tkeys in keys_by_tier.values():
        for i in range(len(tkeys)):
            for j in range(i + 1, len(tkeys)):
                run_cli(["jira", "issue", "link", tkeys[i], tkeys[j], "relates to"])


def _read_xlsx_sheets_stdlib(xlsx_path: Path) -> dict[str, list[dict[str, str]]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    with zipfile.ZipFile(xlsx_path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.findall(".//m:t", ns)))
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}

        out: dict[str, list[dict[str, str]]] = {}
        for sh in wb.findall("m:sheets/m:sheet", ns):
            name = sh.attrib["name"]
            rid = sh.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
            target = rid_to_target[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            ws = ET.fromstring(zf.read(target))
            grid: list[list[str]] = []
            for row in ws.findall("m:sheetData/m:row", ns):
                vals: dict[int, str] = {}
                for c in row.findall("m:c", ns):
                    ref = c.attrib.get("r", "A1")
                    col_s = "".join(ch for ch in ref if ch.isalpha())
                    cidx = 0
                    for ch in col_s:
                        cidx = cidx * 26 + (ord(ch.upper()) - 64)
                    ctype = c.attrib.get("t", "")
                    v_el = c.find("m:v", ns)
                    is_el = c.find("m:is", ns)
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        val = shared[int(v_el.text)]
                    elif ctype == "inlineStr" and is_el is not None:
                        val = "".join(t.text or "" for t in is_el.findall(".//m:t", ns))
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    else:
                        val = ""
                    vals[cidx] = val.strip()
                if vals:
                    max_c = max(vals)
                    grid.append([vals.get(i, "") for i in range(1, max_c + 1)])
            if grid:
                hdr = grid[0]
                out[name] = [
                    {hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr)) if hdr[i]}
                    for r in grid[1:]
                    if any(r)
                ]
        return out


def _ntn_prop_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (str, int, float, bool)):
        return str(val)
    if isinstance(val, dict):
        for k in ("name", "content", "plain_text", "number", "string"):
            if k in val and val[k] is not None:
                return str(val[k])
        for k in ("title", "rich_text"):
            if isinstance(val.get(k), list):
                return "".join(_ntn_prop_str(x) for x in val[k])
        if isinstance(val.get("select"), dict):
            return str(val["select"].get("name") or "")
        if isinstance(val.get("status"), dict):
            return str(val["status"].get("name") or "")
    if isinstance(val, list):
        return "".join(_ntn_prop_str(x) for x in val)
    return str(val)


def solve_xfer_supplier_pipeline(ea: dict[str, Any]) -> None:
    sup_res = run_json(["ntn", "datasources", "resolve", "db_commerce_suppliers", "--json"])
    sup_ds_id = (sup_res.get("results") or [sup_res])[0]["id"]
    po_res = run_json(["ntn", "datasources", "resolve", "db_commerce_purchase_orders", "--json"])
    po_ds_id = (po_res.get("results") or [po_res])[0]["id"]

    def query_all(ds_id: str) -> list[dict[str, Any]]:
        pages: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            argv = ["ntn", "datasources", "query", ds_id, "--limit", "100", "--json"]
            if cursor:
                argv.extend(["--start-cursor", str(cursor)])
            resp = run_json(argv)
            pages.extend(resp.get("results") or [])
            if not resp.get("has_more"):
                break
            cursor = resp.get("next_cursor")
            if not cursor:
                break
        return pages

    sup_pages = query_all(sup_ds_id)
    po_pages = query_all(po_ds_id)

    wb_path = next(Path("/task/workspace").glob("*.xlsx"))
    wb = _read_xlsx_sheets_stdlib(wb_path)

    owners_by_id: dict[str, str] = {}
    for r in wb.get("ProcurementOwners", []):
        oid = r.get("employee_id") or r.get("owner_id") or r.get("OwnerID") or r.get("id") or ""
        fn = r.get("full_name") or r.get("FullName") or r.get("name") or ""
        if oid:
            owners_by_id[oid] = fn

    master_by_sup: dict[str, dict[str, str]] = {}
    for r in wb.get("SupplierMaster", []):
        sn = r.get("supplier") or r.get("Supplier") or r.get("supplier_name") or ""
        if sn:
            master_by_sup[sn] = r

    buckets = wb.get("DealSizeBuckets", [])

    sup_grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in sup_pages:
        props = p.get("properties") or {}
        sname = _ntn_prop_str(props.get("Supplier")).strip()
        if sname:
            sup_grouped[sname].append(p)

    po_totals: dict[str, int] = defaultdict(int)
    valid_statuses = {s.casefold() for s in ea["rules"]["normal_po_statuses"]}
    for p in po_pages:
        props = p.get("properties") or {}
        sname = _ntn_prop_str(props.get("Supplier")).strip()
        st = _ntn_prop_str(props.get("Status")).strip().casefold()
        if sname and st in valid_statuses:
            raw_v = re.sub(r"[^0-9.-]", "", _ntn_prop_str(props.get("ValueUSD")))
            if raw_v:
                po_totals[sname] += int(round(float(raw_v)))

    in_scope_specs = []
    min_usd = int(ea["rules"]["material_volume_min_usd"])
    for sname, spages in sorted(sup_grouped.items()):
        certs = [_ntn_prop_str((p.get("properties") or {}).get("CertificationStatus")).strip().casefold() for p in spages]
        if any(c == "hold" for c in certs):
            continue
        tot = po_totals.get(sname, 0)
        if tot < min_usd:
            continue

        deal_size, size_label, jprio = "Standard", "size-standard", "Medium"
        for b in buckets:
            bmin_s = re.sub(r"[^0-9.]", "", b.get("min_usd") or b.get("MinUSD") or "0")
            bmax_s = re.sub(r"[^0-9.]", "", b.get("max_usd") or b.get("MaxUSD") or "")
            bmin = float(bmin_s) if bmin_s else 0.0
            bmax = float(bmax_s) if bmax_s else 1e15
            if bmin <= tot <= bmax:
                deal_size = (b.get("deal_size_label") or b.get("deal_size") or b.get("DealSize") or b.get("bucket") or "Standard").strip()
                size_label = (b.get("size_label_jira") or b.get("size_label") or b.get("jira_label") or f"size-{deal_size.lower()}").strip()
                jprio = (b.get("jira_priority") or b.get("priority") or b.get("Priority") or ("Highest" if deal_size == "Large" else ("High" if deal_size == "Medium" else "Medium"))).strip()
                break

        mrec = master_by_sup.get(sname, {})
        owner_id = mrec.get("primary_owner_id") or mrec.get("owner_id") or ""
        owner_name = owners_by_id.get(owner_id, "")
        if not owner_name:
            modal = Counter(_ntn_prop_str((p.get("properties") or {}).get("Owner")).strip() for p in spages)
            owner_name = modal.most_common(1)[0][0] if modal else "Iris Wang"

        cat = mrec.get("primary_category") or _ntn_prop_str((spages[0].get("properties") or {}).get("Category")).strip() or "general"
        cat_slug = re.sub(r"[^a-z0-9]+", "-", cat.lower()).strip("-")
        cat_label = f"category-{cat_slug}"
        pids = sorted(str(p["id"]) for p in spages)
        in_scope_specs.append((sname, tot, deal_size, size_label, jprio, owner_name, cat_label, pids))

    me_user = run_cli(["jira", "me"], check=False).stdout.strip() or "pm@northbridge.example.com"
    epic_desc = (
        f"Supplier Deal Pipeline Q3 Onboarding\\n"
        f"Reporter / Current User: {me_user} | Project Lead: admin@example.com\\n"
        f"Board: Project Alpha Board | Active Sprint: PROJ Sprint 1\\n"
        f"Source supplier due diligence datasource {sup_ds_id} and purchase order datasource {po_ds_id}\\n"
        f"Qualified Suppliers: {', '.join(x[0] for x in in_scope_specs)}"
    )
    epic_key = jira_create_epic(ea["jira_project"], ea["epic_summary"], ea["epic_summary"], epic_desc)

    by_cohort: dict[str, list[str]] = defaultdict(list)
    for sname, tot, dsize, slbl, jprio, owner, clbl, pids in in_scope_specs:
        tkey = jira_create_task(
            ea["jira_project"],
            f"[{dsize}] {sname} - ${tot:,} - Owner: {owner}",
            "Initializing deal pipeline issue",
            priority=jprio,
            labels=["deal-pipeline", slbl, clbl],
        )
        desc = (
            f"Issue: {tkey} | Epic: {epic_key}\\n"
            f"Supplier: {sname} | Deal Size: {dsize} | Active PO Volume: ${tot:,} ({tot} USD)\\n"
            f"Assigned Owner: {owner}\\n"
            f"Supplier due diligence datasource {sup_ds_id} | Notion pages: {', '.join(pids)}\\n"
            f"Purchase order datasource {po_ds_id}"
        )
        run_cli(["jira", "issue", "edit", tkey, "-b", desc])
        run_cli(["jira", "issue", "link", tkey, epic_key, ea.get("jira_link_type", "relates to")])
        run_cli([
            "jira", "issue", "comment", "add", tkey,
            f"Pipeline trace: {sname} qualified with ${tot:,} ({tot}) active purchase order (PO) volume; Deal Size: {dsize}; Owner: {owner}; Notion page IDs: {', '.join(pids)}.",
        ])
        if dsize == ea["rules"]["executive_intro_deal_size"]:
            run_cli(["jira", "issue", "comment", "add", tkey, "Executive introduction reminder required for Large deal onboarding."])
        run_cli(["jira", "issue", "move", tkey, "In Progress"])
        run_cli(["jira", "issue", "move", tkey, "In Review"])
        by_cohort[dsize].append(tkey)

    for keys in by_cohort.values():
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                run_cli(["jira", "issue", "link", keys[i], keys[j], ea.get("jira_link_type", "relates to")])


def main() -> int:
    payload_path = Path(__file__).resolve().parent / "oracle_payload.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    tid = payload["task_id"]
    ea = payload.get("expected_answer") or {}

    dispatch = {
        "cli-stripe-billing-audit-repair": lambda: solve_stripe_billing_audit_repair(ea),
        "cli-stripe-fleet-pricing-rollout": solve_stripe_fleet_pricing_rollout,
        "cli-stripe-invoice-reconciliation": solve_stripe_invoice_reconciliation,
        "cli-stripe-ops-gauntlet": solve_stripe_ops_gauntlet,
        "cli-stripe-saas-subscription-onboard": solve_stripe_saas_subscription_onboard,
        "cli-stripe-supplier-payment-refund": solve_stripe_supplier_payment_refund,
        "cli-stripe-trial-conversion": solve_stripe_trial_conversion,
        "cli-stripe-webhook-payment-pipeline": solve_stripe_webhook_payment_pipeline,
        "cli-xfer-customs-dual-source-reconciliation": lambda: solve_xfer_dual_source(ea),
        "cli-xfer-customs-export-control-relabel": lambda: solve_xfer_export_control_relabel(ea),
        "cli-xfer-customs-freight-anomaly-trace": lambda: solve_xfer_freight_anomaly_trace(ea),
        "cli-xfer-customs-medtech-quality-dossier-control": lambda: solve_xfer_medtech_dossier(ea),
        "cli-xfer-customs-procurement-control-tower": lambda: solve_xfer_procurement_control_tower(ea),
        "cli-xfer-customs-supplier-roster-refresh": lambda: solve_xfer_supplier_roster_refresh(ea),
        "cli-xfer-customs-tiered-approval-routing": lambda: solve_xfer_tiered_approval_routing(ea),
        "cli-xfer-customs-trade-finance-pipeline": lambda: solve_xfer_trade_finance_pipeline(ea),
        "cli-xfer-customs-zibo-regulated-evidence-room": lambda: solve_xfer_zibo_evidence_room(ea),
        "cli-xfer-fda-drug-recall-credit-freeze": lambda: solve_xfer_fda_recall(ea),
        "cli-xfer-fda-food-recall-war-room": lambda: solve_xfer_fda_recall(ea),
        "cli-xfer-invoice-followup-task-queue": lambda: solve_xfer_invoice_followup(ea),
        "cli-xfer-subscription-anomaly-jira-followup": lambda: solve_xfer_subscription_anomaly(ea),
        "cli-xfer-supplier-pipeline-deal-tracker": lambda: solve_xfer_supplier_pipeline(ea),
    }
    if tid not in dispatch:
        raise ValueError(f"Unhandled Shard 5 task_id: {tid!r}")
    dispatch[tid]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

SHARD5_TASK_IDS = {
    "cli-stripe-billing-audit-repair",
    "cli-stripe-fleet-pricing-rollout",
    "cli-stripe-invoice-reconciliation",
    "cli-stripe-ops-gauntlet",
    "cli-stripe-saas-subscription-onboard",
    "cli-stripe-supplier-payment-refund",
    "cli-stripe-trial-conversion",
    "cli-stripe-webhook-payment-pipeline",
    "cli-xfer-customs-dual-source-reconciliation",
    "cli-xfer-customs-export-control-relabel",
    "cli-xfer-customs-freight-anomaly-trace",
    "cli-xfer-customs-medtech-quality-dossier-control",
    "cli-xfer-customs-procurement-control-tower",
    "cli-xfer-customs-supplier-roster-refresh",
    "cli-xfer-customs-tiered-approval-routing",
    "cli-xfer-customs-trade-finance-pipeline",
    "cli-xfer-customs-zibo-regulated-evidence-room",
    "cli-xfer-fda-drug-recall-credit-freeze",
    "cli-xfer-fda-food-recall-war-room",
    "cli-xfer-invoice-followup-task-queue",
    "cli-xfer-subscription-anomaly-jira-followup",
    "cli-xfer-supplier-pipeline-deal-tracker",
}


def write_shard5_solution(task_id: str, case_dir: Path, solution_dir: Path) -> bool:
    if task_id not in SHARD5_TASK_IDS:
        return False
    ea_path = case_dir / "private" / "expected_answer.json"
    ea = json.loads(ea_path.read_text(encoding="utf-8")) if ea_path.is_file() else {}
    payload = {"task_id": task_id, "expected_answer": ea}
    (solution_dir / "oracle_payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (solution_dir / "oracle_solve.py").write_text(SHARD5_RUNTIME_SOLVER_PY, encoding="utf-8")
    return True
