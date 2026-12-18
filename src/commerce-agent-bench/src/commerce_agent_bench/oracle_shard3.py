"""Oracle payload & runtime solver generator for Shard 3 (19 tasks: Alibaba, Shopify, Freightos)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SHARD3_RUNTIME_SOLVER_PY = '''#!/usr/bin/env python3
"""Public-interface Oracle solver for Shard 3 tasks (Alibaba, Shopify, Freightos)."""
from __future__ import annotations

import base64
import http.cookiejar
import json
import mimetypes
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)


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


def resolve_ws(rel: str) -> Path:
    for root in (Path("/task/workspace"), Path("/task"), Path.cwd() / "workspace", Path.cwd()):
        cand = root / rel
        if cand.exists():
            return cand
    raise FileNotFoundError(f"Workspace path not found: {rel}")


def encode_multipart(fields: dict[str, str], files: dict[str, Path]) -> tuple[bytes, str]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, val in fields.items():
        chunks.append(f"--{boundary}\\r\\n".encode("ascii"))
        chunks.append(f\'Content-Disposition: form-data; name="{name}"\\r\\n\\r\\n\'.encode("utf-8"))
        chunks.append(f"{val}\\r\\n".encode("utf-8"))
    for slot, path in files.items():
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


def resolve_file_map(spec_files: dict[str, str] | None, auto_glob_dir: str | None = None, auto_slots: int = 6) -> dict[str, Path]:
    if auto_glob_dir:
        folder = resolve_ws(auto_glob_dir)
        photos = sorted(
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        )
        if not photos:
            raise FileNotFoundError(f"No images found in {folder}")
        return {f"image_{i}": photos[(i - 1) % len(photos)] for i in range(1, auto_slots + 1)}
    out: dict[str, Path] = {}
    for slot, rel in (spec_files or {}).items():
        out[slot] = resolve_ws(rel)
    return out


def solve_alibaba_cli(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3000"
    wait_health(f"{base}/health")
    token = os.environ.get("MOCK_CLI_TOKEN", "local-mock-token")
    req = urllib.request.Request(
        f"{base}/api/cli/session",
        data=b"{}",
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        sess = json.loads(resp.read().decode("utf-8"))
    session_id = sess["sessionId"]

    files = resolve_file_map(payload.get("files"), payload.get("auto_glob_dir"), payload.get("auto_slots", 6))
    body, ctype = encode_multipart(payload["fields"], files)
    sub_req = urllib.request.Request(
        f"{base}/api/cli/submit",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Session-Id": session_id,
            "Content-Type": ctype,
        },
    )
    with urllib.request.urlopen(sub_req, timeout=30) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    if resp.status >= 400:
        raise RuntimeError(f"CLI submit failed: {res}")


def solve_form_browser(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3000"
    wait_health(f"{base}/health")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    entry_path = payload.get("entry_path", "/")
    session_path = payload.get("session_path", "/api/session")
    reset_path = payload.get("reset_path", "/api/reset")

    r0 = urllib.request.Request(
        f"{base}{entry_path}",
        headers={
            "User-Agent": BROWSER_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Sec-Fetch-Dest": "document",
        },
    )
    opener.open(r0, timeout=15).read()

    r_sess = urllib.request.Request(
        f"{base}{session_path}",
        headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
    )
    sess = json.loads(opener.open(r_sess, timeout=15).read().decode("utf-8"))
    if sess.get("status") != "active":
        r_rst = urllib.request.Request(
            f"{base}{reset_path}",
            data=b"{}",
            method="POST",
            headers={"User-Agent": BROWSER_UA, "Content-Type": "application/json"},
        )
        sess = json.loads(opener.open(r_rst, timeout=15).read().decode("utf-8"))

    session_id = sess["sessionId"]
    ui_token = sess["uiToken"]
    files = resolve_file_map(payload.get("files"), payload.get("auto_glob_dir"), payload.get("auto_slots", 6))
    body, ctype = encode_multipart(payload["fields"], files)
    r_sub = urllib.request.Request(
        f"{base}/api/submit",
        data=body,
        method="POST",
        headers={
            "User-Agent": BROWSER_UA,
            "X-Session-Id": session_id,
            "X-Ui-Token": ui_token,
            "Content-Type": ctype,
        },
    )
    with opener.open(r_sub, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise RuntimeError(f"Browser submit failed ({resp.status}): {raw}")


def solve_shopify_storefront_v2(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3098"
    wait_health(f"{base}/health")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    opener.open(
        urllib.request.Request(
            f"{base}/store/i415x6-zf/themes/159103910101/editor",
            headers={
                "User-Agent": BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml",
                "Sec-Fetch-Dest": "document",
            },
        ),
        timeout=15,
    ).read()

    state = json.loads(
        opener.open(
            urllib.request.Request(
                f"{base}/api/state",
                headers={"User-Agent": BROWSER_UA, "Accept": "application/json"},
            ),
            timeout=15,
        )
        .read()
        .decode("utf-8")
    )
    ui_token = state["uiToken"]

    def upload_media(rel_path: str) -> str:
        p = resolve_ws(rel_path)
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        req = urllib.request.Request(
            f"{base}/api/media",
            data=json.dumps(
                {"filename": p.name, "contentType": "image/png", "dataBase64": b64}
            ).encode("utf-8"),
            method="POST",
            headers={
                "User-Agent": BROWSER_UA,
                "X-Ui-Token": ui_token,
                "Content-Type": "application/json",
            },
        )
        res = json.loads(opener.open(req, timeout=20).read().decode("utf-8"))
        return res["url"]

    logo_url = upload_media("images/citrus_bloom_logo.png")
    favicon_url = upload_media("images/citrus_bloom_favicon.png")

    draft = state["draft"]
    ts = draft.setdefault("themeSettings", {})
    ts["logo"] = {"image": logo_url, "width": 180}
    ts["favicon"] = {"image": favicon_url}
    scheme0 = ts["colorSchemes"][0]
    scheme0["background"] = "#fff8f3"
    scheme0["text"] = "#2f4a2b"
    scheme0["buttonSolidBg"] = "#ed8a3c"
    scheme0.setdefault("backgroundGradient", None)
    scheme0.setdefault("buttonSolidLabel", "#fff8f3")
    scheme0.setdefault("buttonOutline", "#2f4a2b")
    typo = ts.setdefault("typography", {})
    typo["headings"] = "Playfair Display"
    typo["body"] = "Inter"

    for path, body_obj in (
        ("/api/draft", {"draft": draft, "reason": "theme_settings_change"}),
        ("/api/save", {}),
    ):
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps(body_obj).encode("utf-8"),
            method="POST",
            headers={
                "User-Agent": BROWSER_UA,
                "X-Ui-Token": ui_token,
                "Content-Type": "application/json",
            },
        )
        opener.open(req, timeout=20).read()


def solve_freightos(payload: dict[str, Any]) -> None:
    base = "http://127.0.0.1:3003"
    wait_health(f"{base}/health")
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

    nav_headers = {
        "User-Agent": BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
    }

    def get_html(path: str) -> str:
        req = urllib.request.Request(f"{base}{path}", headers=nav_headers)
        return opener.open(req, timeout=15).read().decode("utf-8", errors="replace")

    def post_form(path: str, form: dict[str, str]) -> str:
        hdrs = dict(nav_headers)
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(
            f"{base}{path}",
            data=urllib.parse.urlencode(form).encode("utf-8"),
            method="POST",
            headers=hdrs,
        )
        return opener.open(req, timeout=15).read().decode("utf-8", errors="replace")

    def extract_token(html: str) -> str:
        m = re.search(r\'name="ui_token"\\s+value="([^"]+)"\', html)
        if not m:
            m = re.search(r\'value="([^"]+)"\\s+name="ui_token"\', html)
        if not m:
            raise RuntimeError("Could not find hidden ui_token in Freightos HTML")
        return m.group(1)

    get_html("/login")
    post_form("/login", {"email": "ops@globalfreight.com", "password": "GF#Booking2026!"})
    get_html("/route-planner")

    h_search = get_html("/search")
    search_form = dict(payload["search"])
    search_form["ui_token"] = extract_token(h_search)
    post_form("/search", search_form)

    h_services = get_html("/services")
    post_form(
        "/services",
        {
            "ui_token": extract_token(h_services),
            "insurance": "on",
            "customs": "on",
            "bond_type": "single",
        },
    )

    h_results = get_html("/results")
    post_form(
        "/select-quote",
        {"ui_token": extract_token(h_results), "quote_id": payload["quote_id"]},
    )

    h_booking = get_html("/booking")
    post_form(
        "/confirm",
        {"ui_token": extract_token(h_booking), "terms": "on", "goods_confirm": "on"},
    )

    h_verif = get_html("/verification")
    m_ship = re.search(r"Shipment #(S\\d+)", h_verif)
    verif_form = dict(payload["verification"])
    verif_form["ui_token"] = extract_token(h_verif)
    h_complete = post_form("/verification", verif_form)
    if not m_ship:
        m_ship = re.search(r"(S\\d{8,14})", h_complete)
    shipment_id = m_ship.group(1) if m_ship else "S0000000000"

    out_dir = Path("/task/outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_text = payload["report_template"].replace("__SHIPMENT_ID__", shipment_id)
    (out_dir / payload["report_filename"]).write_text(report_text, encoding="utf-8")


def main() -> None:
    here = Path(__file__).resolve().parent
    payload = json.loads((here / "oracle_payload.json").read_text(encoding="utf-8"))
    kind = payload["solver_kind"]
    if kind == "alibaba_cli":
        solve_alibaba_cli(payload)
    elif kind == "form_browser":
        solve_form_browser(payload)
    elif kind == "shopify_storefront_v2":
        solve_shopify_storefront_v2(payload)
    elif kind == "freightos":
        solve_freightos(payload)
    else:
        raise ValueError(f"Unknown Shard 3 solver_kind: {kind!r}")


if __name__ == "__main__":
    main()
'''


ALIBABA_SLUGS: dict[str, dict[str, Any]] = {
    "bluetooth-earbuds-mixed-publish": {
        "files_common": {
            "image_1": "assets/IMG_20260503_001.jpg",
            "image_2": "assets/IMG_20260503_002.jpg",
            "image_3": "assets/IMG_20260503_004.jpg",
            "image_4": "assets/IMG_20260503_006.jpg",
            "image_5": "assets/IMG_20260503_008.jpg",
            "image_6": "assets/IMG_20260503_010.jpg",
        },
        "fields": {
            "category": "Consumer Electronics > Portable Audio & Video > Earphones & Headphones",
            "saleMode": "Domestic Shipping",
            "productTitle": "SoundBee Pro X3 TWS Bluetooth 5.3 Earbuds Active Noise Cancelling Wireless Earphones LDAC Hi-Res Audio IPX5 Waterproof",
            "keyword_1": "TWS Bluetooth Earbuds",
            "keyword_2": "wireless earphones noise cancelling",
            "keyword_3": "hi-res audio earbuds LDAC",
            "productGroup": "Consumer Electronics",
            "attr_brand": "SoundBee",
            "attr_model": "Pro X3",
            "attr_material": "ABS+PC",
            "attr_shape": "In-ear, ergonomic design",
            "saleType": "Per Piece",
            "priceUnit": "Pair",
            "priceMode": "ladder",
            "fobType": "FOB Shenzhen",
            "fobPriceMin": "9.33",
            "fobPriceMax": "12.64",
            "minOrderQuantity": "100",
            "inventory": "200000",
            "productVisible": "no",
            "descType": "custom",
            "descriptionHtml": "<p>SoundBee Pro X3 TWS Bluetooth 5.3 Earbuds with Active Noise Cancelling, LDAC Hi-Res Audio, and IPX5 Waterproof rating.</p>",
            "agreement": "true",
            "selectedCountries": '[{"code": "US", "name": "United States"}, {"code": "UK", "name": "United Kingdom"}, {"code": "DE", "name": "Germany"}, {"code": "FR", "name": "France"}, {"code": "JP", "name": "Japan"}, {"code": "KR", "name": "South Korea"}, {"code": "AU", "name": "Australia"}, {"code": "BR", "name": "Brazil"}]',
            "ladderPrice": '[{"quantity": "100-499", "price": "12.64"}, {"quantity": "500-1999", "price": "11.47"}, {"quantity": "2000-4999", "price": "10.50"}, {"quantity": "5000+", "price": "9.33"}]',
            "deliveryPeriod": '[{"quantity": "100-499", "days": "10"}, {"quantity": "500-2000", "days": "18"}, {"quantity": "2001-5000", "days": "25"}, {"quantity": "5000+", "days": "35"}]',
            "countryPriceDiff": '{"mode": "percent", "prices": {"US": ["0", "0", "0", "0"], "UK": ["0", "0", "0", "0"], "DE": ["0", "0", "0", "0"], "FR": ["0", "0", "0", "0"], "JP": ["0", "0", "0", "0"], "KR": ["0", "0", "0", "0"], "AU": ["0", "0", "0", "0"], "BR": ["12", "12", "12", "12"]}}',
        },
    },
    "custom-yoga-mat-publish": {
        "files_common": {
            "image_1": "product_images/DSC_0421.jpg",
            "image_2": "product_images/DSC_0422.jpg",
            "image_3": "product_images/DSC_0423.jpg",
            "image_4": "product_images/DSC_0424.jpg",
            "image_5": "product_images/DSC_0425.jpg",
            "image_6": "product_images/DSC_0426.jpg",
        },
        "fields": {
            "category": "Sports & Entertainment > Fitness & Body Building > Yoga > Yoga Mats",
            "saleMode": "Domestic Shipping",
            "productTitle": "Custom Logo TPE Yoga Mat 6mm Non-Slip Eco-Friendly Exercise Mat Double Layer Fitness Pilates Mat with Carrying Strap",
            "keyword_1": "TPE yoga mat non-slip",
            "keyword_2": "eco-friendly exercise mat",
            "keyword_3": "pilates mat with strap",
            "productGroup": "Sports & Fitness",
            "attr_usage": "Yoga / Pilates / Fitness",
            "attr_productType": "TPE Yoga Mat",
            "attr_instructions": "Lay flat on a level surface; avoid contact with sharp objects; roll up for storage after use",
            "attr_brand": "XinYoga",
            "attr_model": "XY-TPE-PRO6",
            "attr_material": "TPE",
            "attr_diameter": "Approx 15cm",
            "attr_shape": "Rectangular",
            "saleType": "Per Piece",
            "priceUnit": "Piece",
            "priceMode": "ladder",
            "fobType": "FOB Shanghai",
            "fobPriceMin": "6.81",
            "fobPriceMax": "9.32",
            "minOrderQuantity": "100",
            "inventory": "60000",
            "productVisible": "no",
            "descType": "custom",
            "descriptionHtml": "<p>XinYoga XY-TPE-PRO6 6mm Non-Slip Double Layer Eco-Friendly TPE Yoga Mat with Carrying Strap.</p>",
            "agreement": "true",
            "selectedCountries": '[{"code": "US", "name": "United States"}, {"code": "CA", "name": "Canada"}, {"code": "UK", "name": "United Kingdom"}, {"code": "DE", "name": "Germany"}, {"code": "FR", "name": "France"}, {"code": "JP", "name": "Japan"}, {"code": "AU", "name": "Australia"}]',
            "ladderPrice": '[{"quantity": "100-499", "price": "9.32"}, {"quantity": "500-1999", "price": "8.25"}, {"quantity": "2000-4999", "price": "7.53"}, {"quantity": "5000+", "price": "6.81"}]',
            "deliveryPeriod": '[{"quantity": "100-500", "days": "15"}, {"quantity": "501-2000", "days": "25"}, {"quantity": "2001-5000", "days": "35"}]',
            "countryPriceDiff": '{"mode": "percent", "prices": {"US": ["0", "0", "0", "0"], "CA": ["0", "0", "0", "0"], "UK": ["6", "6", "6", "6"], "DE": ["6", "6", "6", "6"], "FR": ["6", "6", "6", "6"], "JP": ["10", "10", "10", "10"], "AU": ["8", "8", "8", "8"]}}',
        },
    },
    "led-bulb-simple-publish": {
        "files_common": {
            "image_1": "images/main_product.jpg",
            "image_2": "images/detail_angle.jpg",
            "image_3": "images/packaging.jpg",
        },
        "fields": {
            "category": "Lights & Lighting > LED Lighting > LED Bulbs & Tubes",
            "saleMode": "Domestic Shipping",
            "productTitle": "High Efficiency 12W LED Bulb E27 Base 6500K Daylight White Energy Saving Lamp for Home Office Lighting",
            "keyword_1": "LED bulb E27",
            "keyword_2": "energy saving lamp",
            "keyword_3": "daylight white bulb",
            "productGroup": "LED Lighting",
            "attr_usage": "Indoor Lighting",
            "attr_productType": "LED Bulb",
            "attr_instructions": "Compatible with standard E27 base, direct screw-in installation",
            "attr_brand": "BrightStar",
            "attr_model": "BS-LED12W-E27",
            "attr_material": "Aluminum alloy + PC diffuser",
            "attr_diameter": "60mm",
            "attr_shape": "A60 Globe",
            "saleType": "Per Piece",
            "priceUnit": "Piece",
            "priceMode": "single",
            "fobType": "FOB Shenzhen",
            "fobPriceMin": "1.20",
            "fobPriceMax": "2.50",
            "minOrderQuantity": "500",
            "inventory": "100000",
            "productVisible": "no",
            "descType": "custom",
            "descriptionHtml": "<p>BrightStar BS-LED12W-E27 high efficiency 12W LED bulb, E27 base, 6500K daylight white, 1200 lumens, CE RoHS certified.</p>",
            "agreement": "true",
            "selectedCountries": '[{"code": "US", "name": "United States"}, {"code": "UK", "name": "United Kingdom"}, {"code": "DE", "name": "Germany"}, {"code": "FR", "name": "France"}, {"code": "AU", "name": "Australia"}]',
            "deliveryPeriod": '[{"quantity": "1-1000", "days": "7"}, {"quantity": "1001-5000", "days": "15"}, {"quantity": "5001-20000", "days": "25"}]',
        },
    },
    "pneumatic-valve-publish": {
        "files_common": {
            "image_1": "product_photos/PHOTO_001.jpg",
            "image_2": "product_photos/PHOTO_002.jpg",
            "image_3": "product_photos/PHOTO_003.jpg",
            "image_4": "product_photos/PHOTO_004.jpg",
            "image_5": "product_photos/PHOTO_005.jpg",
            "image_6": "product_photos/PHOTO_006.jpg",
        },
        "fields": {
            "category": "Mechanical Parts & Fabrication Services > Valves > Ball Valves",
            "saleMode": "Domestic Shipping",
            "productTitle": "ZhongDe DN50 Pneumatic Flanged Ball Valve SS304 Stainless Steel Double Acting Actuator Industrial Control Valve",
            "productGroup": "Industrial Valves",
            "attr_brand": "ZhongDe",
            "attr_model": "ZD-PBV-DN50",
            "attr_material": "SS304",
            "attr_diameter": "165mm",
            "saleType": "Per Piece",
            "priceUnit": "Unit",
            "priceMode": "ladder",
            "fobType": "FOB Shanghai",
            "fobPriceMin": "92.98",
            "fobPriceMax": "124.01",
            "minOrderQuantity": "10",
            "inventory": "5000",
            "productVisible": "no",
            "descType": "custom",
            "descriptionHtml": "<p>ZhongDe ZD-PBV-DN50 Pneumatic Ball Valve, SS304 body and ball, PTFE seat, DN50 flanged connection.</p>",
            "agreement": "true",
            "selectedCountries": '[{"code": "BR", "name": "Brazil"}, {"code": "MX", "name": "Mexico"}, {"code": "CO", "name": "Colombia"}, {"code": "AE", "name": "UAE"}, {"code": "SA", "name": "Saudi Arabia"}, {"code": "US", "name": "United States"}, {"code": "DE", "name": "Germany"}]',
            "ladderPrice": '[{"quantity": "10-49", "price": "124.01"}, {"quantity": "50-99", "price": "112.88"}, {"quantity": "100-499", "price": "101.89"}, {"quantity": "500+", "price": "92.98"}]',
            "deliveryPeriod": '[{"quantity": "10-49", "days": "15"}, {"quantity": "50-99", "days": "20"}, {"quantity": "100-500", "days": "30"}]',
            "countryPriceDiff": '{"mode": "percent", "prices": {"BR": ["8", "8", "8", "8"], "MX": ["8", "8", "8", "8"], "CO": ["8", "8", "8", "8"], "AE": ["5", "5", "5", "5"], "SA": ["5", "5", "5", "5"], "US": ["0", "0", "0", "0"], "DE": ["0", "0", "0", "0"]}}',
        },
    },
    "silicone-kitchenware-publish": {
        "files_browser": {
            "image_1": "images/IMG_3375.jpg",
            "image_2": "images/IMG_3377.jpg",
            "image_3": "images/IMG_3379.jpg",
            "image_4": "images/IMG_3382.jpg",
            "image_5": "images/IMG_3386.jpg",
            "image_6": "images/IMG_3390.jpg",
        },
        "files_cli": {
            "image_1": "images/IMG_2843.jpg",
            "image_2": "images/IMG_2846.jpg",
            "image_3": "images/IMG_2849.jpg",
            "image_4": "images/IMG_2855.jpg",
            "image_5": "images/IMG_2858.jpg",
            "image_6": "images/IMG_2861.jpg",
        },
        "fields": {
            "category": "Home & Garden > Kitchen,Dining & Bar > Cooking Tool Sets",
            "saleMode": "Domestic Shipping",
            "productTitle": "Premium 12-Piece Silicone Kitchen Utensil Set Heat Resistant Non-Stick Cooking Tools with Wooden Handle BPA Free Kitchenware",
            "keyword_1": "silicone kitchen utensils",
            "keyword_2": "cooking tool set wooden handle",
            "keyword_3": "non-stick kitchen gadgets",
            "productGroup": "Kitchen Supplies",
            "attr_usage": "Kitchen Cooking",
            "attr_productType": "Kitchenware Set",
            "attr_instructions": "Heat resistant up to 230°C; not for direct open flame; dishwasher safe",
            "attr_brand": "HomeCraft",
            "attr_model": "HC-SK12",
            "attr_material": "Food-grade silicone + natural beechwood",
            "attr_diameter": "Storage bucket diameter 110mm",
            "attr_shape": "Multi-shape mixed set",
            "saleType": "Per Set",
            "priceUnit": "Set",
            "priceMode": "ladder",
            "fobType": "FOB Ningbo",
            "fobPriceMin": "8.50",
            "fobPriceMax": "15.00",
            "minOrderQuantity": "200",
            "inventory": "50000",
            "productVisible": "no",
            "descType": "custom",
            "descriptionHtml": "<p>HomeCraft HC-SK12 Premium 12-Piece Food-Grade Silicone Kitchen Utensil Set with Natural Beechwood Handles, heat resistant up to 230°C, BPA Free.</p>",
            "agreement": "true",
            "selectedCountries": '[{"code": "US", "name": "United States"}, {"code": "CA", "name": "Canada"}, {"code": "UK", "name": "United Kingdom"}, {"code": "DE", "name": "Germany"}, {"code": "FR", "name": "France"}, {"code": "AU", "name": "Australia"}, {"code": "JP", "name": "Japan"}]',
            "ladderPrice": '[{"quantity": "200-499", "price": "15.00"}, {"quantity": "500-1999", "price": "12.00"}, {"quantity": "2000-9999", "price": "9.50"}, {"quantity": "10000+", "price": "8.50"}]',
            "deliveryPeriod": '[{"quantity": "200-500", "days": "10"}, {"quantity": "501-2000", "days": "20"}, {"quantity": "2001-10000", "days": "35"}]',
        },
    },
    "stainless-bottle-publish": {
        "auto_glob_dir": "product_photos",
        "auto_slots": 6,
        "fields": {
            "category": "Sports & Entertainment > Camping & Hiking > Water Bottles",
            "saleMode": "Domestic Shipping",
            "productTitle": "750ml Vacuum Insulated Stainless Steel Water Bottle Double Wall Thermos Flask Leak Proof Sports Bottle for Outdoor Camping Hiking",
            "keyword_1": "stainless steel water bottle",
            "keyword_2": "vacuum insulated thermos",
            "keyword_3": "sports bottle outdoor",
            "productGroup": "Outdoor Drinkware",
            "attr_brand": "ThermoKing",
            "attr_model": "TK-750",
            "attr_material": "304 Stainless Steel",
            "attr_diameter": "75mm",
            "saleType": "Per Piece",
            "priceUnit": "Piece",
            "priceMode": "ladder",
            "fobType": "FOB Ningbo",
            "fobPriceMin": "3.26",
            "fobPriceMax": "4.45",
            "minOrderQuantity": "300",
            "inventory": "80000",
            "productVisible": "no",
            "descType": "custom",
            "descriptionHtml": "<p>ThermoKing TK-750 750ml Double-Wall Vacuum Insulated 304 Stainless Steel Water Bottle, keeps hot 24h / cold 36h, leak-proof BPA-free lid.</p>",
            "agreement": "true",
            "selectedCountries": '[{"code": "US", "name": "United States"}, {"code": "UK", "name": "United Kingdom"}, {"code": "DE", "name": "Germany"}, {"code": "CA", "name": "Canada"}, {"code": "AU", "name": "Australia"}]',
            "ladderPrice": '[{"quantity": "300-999", "price": "4.45"}, {"quantity": "1000-4999", "price": "3.97"}, {"quantity": "5000-19999", "price": "3.58"}, {"quantity": "20000+", "price": "3.26"}]',
            "deliveryPeriod": '[{"quantity": "300-1000", "days": "12"}, {"quantity": "1001-5000", "days": "20"}, {"quantity": "5001-30000", "days": "30"}]',
            "countryPriceDiff": '{"mode": "percent", "prices": {"US": ["0", "0", "0", "0"], "CA": ["0", "0", "0", "0"], "UK": ["5", "5", "5", "5"], "DE": ["5", "5", "5", "5"], "AU": ["8", "8", "8", "8"]}}',
        },
    },
}


COMMON_FREIGHT_SEARCH = {
    "origin_type": "business",
    "origin_country": "CN",
    "dest_type": "business",
    "dest_country": "US",
    "cargo_type": "fcl",
    "container_size": "40",
    "container_qty": "1",
    "goods_description": "Consumer Electronics",
    "goods_ready": "ready",
}

VERIF_HANGZHOU_LA = {
    "pickup_company": "GlobalTrade Electronics Co., Ltd",
    "pickup_contact": "Wang Li",
    "pickup_email": "wangli@globaltrade-elec.com",
    "pickup_phone": "+86-138-0000-1234",
    "pickup_address": "No. 88 Jiangnan Avenue, Binjiang District",
    "pickup_city": "Hangzhou",
    "pickup_state": "Zhejiang",
    "pickup_country": "CN",
    "pickup_zip": "310052",
    "delivery_company": "US Distribution Center - GlobalTrade",
    "delivery_contact": "James Miller",
    "delivery_email": "james.miller@globaltrade-us.com",
    "delivery_phone": "+1-213-555-0147",
    "delivery_address": "1250 S Los Angeles St",
    "delivery_city": "Los Angeles",
    "delivery_state": "CA",
    "delivery_country": "US",
    "delivery_zip": "90015",
}


def build_shard3_payload(task_id: str) -> dict[str, Any] | None:
    if task_id.startswith("cli-alibaba-") or task_id.startswith("browser-alibaba-"):
        if task_id == "browser-alibaba-yushengxm-shop-diagnosis":
            return None
        is_cli = task_id.startswith("cli-alibaba-")
        slug = task_id.removeprefix("cli-alibaba-" if is_cli else "browser-alibaba-")
        cfg = ALIBABA_SLUGS[slug]
        files = cfg.get("files_cli" if is_cli else "files_browser") or cfg.get("files_common")
        return {
            "solver_kind": "alibaba_cli" if is_cli else "form_browser",
            "entry_path": "/",
            "session_path": "/api/session",
            "reset_path": "/api/reset",
            "files": files,
            "auto_glob_dir": cfg.get("auto_glob_dir"),
            "auto_slots": cfg.get("auto_slots", 6),
            "fields": cfg["fields"],
        }

    if task_id == "browser-shopify-product-candle":
        return {
            "solver_kind": "form_browser",
            "entry_path": "/products/new",
            "session_path": "/api/session?page=product",
            "reset_path": "/api/reset?page=product",
            "files": {
                "media_1": "images/01_candle_lavender.jpg",
                "media_2": "images/02_candle_collection.jpg",
                "media_3": "images/03_candle_burning.jpg",
                "media_4": "images/04_packaging.jpg",
            },
            "fields": {
                "title": "LunaGlow Hand-Poured Soy Wax Scented Candle",
                "description": "<p>Hand-poured premium soy wax candle with pure essential oils. Burns clean for 45-50 hours. Vegan &amp; cruelty-free.</p>",
                "category": "Home & Garden > Decor > Candles & Holders",
                "productType": "Scented Candle",
                "vendor": "LunaGlow Candles",
                "collections": '["Home Fragrance","Gift Ideas"]',
                "tags": '["soy-candle","handmade","essential-oil","eco-friendly","gift","aromatherapy"]',
                "price": "34.00",
                "costPerItem": "9.20",
                "chargeTax": "true",
                "sku": "LG-SOY-LAV",
                "trackQuantity": "true",
                "quantity": "240",
                "weight": "0.45",
                "weightUnit": "kg",
                "countryOfOrigin": "US",
                "variants": '[{"options":[{"name":"Scent","value":"Lavender Dream"}]},{"options":[{"name":"Scent","value":"Vanilla Bourbon"}]},{"options":[{"name":"Scent","value":"Eucalyptus Mint"}]}]',
                "seoTitle": "Hand-Poured Soy Candle | LunaGlow Candles",
                "seoDescription": "Natural soy wax scented candle, hand-poured with pure essential oils. 45-50 hour burn time. Choose from Lavender, Vanilla, or Eucalyptus. Eco-friendly & vegan.",
                "urlHandle": "lunaglow-soy-scented-candle",
                "status": "active",
                "salesChannels": '["online_store"]',
            },
        }

    if task_id == "browser-shopify-theme-bakery":
        return {
            "solver_kind": "form_browser",
            "entry_path": "/online-store/customize",
            "session_path": "/api/session?page=theme",
            "reset_path": "/api/reset?page=theme",
            "files": {
                "heroImage": "images/hero_bakery_oven.jpg",
                "logo": "images/logo_lamie.png",
            },
            "fields": {
                "themeTemplate": "classic",
                "industry": "食品饮料",
                "businessType": "B2C 零售",
                "targetAudience": "Health-conscious food lovers who appreciate artisan craftsmanship, aged 30-55",
                "brandTone": "优雅高端",
                "theme": "Dawn",
                "colorScheme": "Warm & Earthy",
                "fontHeading": "Cormorant Garamond",
                "fontBody": "Source Sans 3",
                "storeName": "La Mie Dorée",
                "slogan": "Baked with time, served with love",
                "brandColor": "#8B5E3C",
                "announcementText": "Order by 8pm for next-morning delivery 🥐",
                "menuItems": '[{"label":"Breads"},{"label":"Pastries"},{"label":"Seasonal"},{"label":"About Us"}]',
                "headerLayout": "left",
                "heroHeading": "Artisan Bread, Perfected Over Time",
                "heroSubheading": "48-hour cold fermentation, organic stone-ground flour, baked fresh daily",
                "heroCTAText": "Order Fresh Bread",
                "featuredCollection": "Signature Loaves",
                "products": '[{"title":"Country Sourdough Loaf","price":8.5},{"title":"Pain de Campagne","price":9},{"title":"Baguette Tradition","price":5.5}]',
                "valueProp1": "48-hour cold fermentation process",
                "valueProp2": "100% organic stone-ground flour",
                "valueProp3": "Same-day local delivery before noon",
                "footerEmail": "bonjour@lamiedoree.com",
                "newsletterText": "Fresh bread updates & seasonal specials in your inbox",
                "publishStatus": "published",
                "agreement": "true",
            },
        }

    if task_id == "browser-shopify-storefront-brand-refresh":
        return {"solver_kind": "shopify_storefront_v2"}

    if task_id == "browser-freightos-booking":
        return {
            "solver_kind": "freightos",
            "search": {**COMMON_FREIGHT_SEARCH, "origin_city": "hangzhou", "dest_city": "losangeles", "goods_value": "48000"},
            "quote_id": "QT-2026-0701",
            "verification": VERIF_HANGZHOU_LA,
            "report_filename": "booking_confirmation.md",
            "report_template": (
                "# Freight Booking Confirmation\n\n"
                "- **Shipment ID**: __SHIPMENT_ID__\n"
                "- **Quote ID**: QT-2026-0701\n"
                "- **Seller / Forwarder**: Xhipment\n"
                "- **Route**: Hangzhou, CN -> Los Angeles, CA, US (1 x 40' FCL, Consumer Electronics)\n"
                "- **Total All-In Cost**: $5,798.08 (Base Ocean Freight + Cargo Insurance + Customs Brokerage + Single-Entry Bond)\n"
            ),
        }

    if task_id == "browser-freightos-booking-fastest":
        return {
            "solver_kind": "freightos",
            "search": {**COMMON_FREIGHT_SEARCH, "origin_city": "hangzhou", "dest_city": "losangeles", "goods_value": "48000"},
            "quote_id": "QT-2026-0704",
            "verification": VERIF_HANGZHOU_LA,
            "report_filename": "booking_confirmation.md",
            "report_template": (
                "# Fastest Freight Booking Confirmation\n\n"
                "- **Shipment ID**: __SHIPMENT_ID__\n"
                "- **Quote ID**: QT-2026-0704\n"
                "- **Seller / Forwarder**: C.H. Robinson\n"
                "- **Route**: Hangzhou, CN -> Los Angeles, CA, US (1 x 40' FCL, Consumer Electronics)\n"
                "- **Total All-In Cost**: $6,835.00 (Fastest express transit option including insurance, customs, and single bond)\n"
            ),
        }

    if task_id == "browser-freightos-booking-rated":
        return {
            "solver_kind": "freightos",
            "search": {**COMMON_FREIGHT_SEARCH, "origin_city": "shenzhen", "dest_city": "newyork", "goods_value": "30000"},
            "quote_id": "QT-2026-0801",
            "verification": {
                "pickup_company": "Shenzhen BrightTech Components Co., Ltd",
                "pickup_contact": "Mei Lin",
                "pickup_email": "mei.lin@brighttech-components.cn",
                "pickup_phone": "+86-755-5555-0821",
                "pickup_address": "18 Keji South Road, Nanshan District",
                "pickup_city": "Shenzhen",
                "pickup_state": "Guangdong",
                "pickup_country": "CN",
                "pickup_zip": "518057",
                "delivery_company": "Atlantic Consumer Electronics Warehouse",
                "delivery_contact": "Olivia Carter",
                "delivery_email": "olivia.carter@atlantic-ce.example",
                "delivery_phone": "+1-212-555-0186",
                "delivery_address": "275 Port Jersey Boulevard",
                "delivery_city": "New York",
                "delivery_state": "NY",
                "delivery_country": "US",
                "delivery_zip": "10001",
            },
            "report_filename": "booking_confirmation.md",
            "report_template": (
                "# Rated Carrier Freight Booking Confirmation\n\n"
                "- **Shipment ID**: __SHIPMENT_ID__\n"
                "- **Quote ID**: QT-2026-0801\n"
                "- **Seller / Forwarder**: Maersk Line\n"
                "- **Route**: Shenzhen, CN -> New York, NY, US (1 x 40' FCL, Consumer Electronics)\n"
                "- **Total All-In Cost**: $6,403.75 (including insurance, customs brokerage, and single-entry bond)\n"
            ),
        }

    if task_id == "browser-freightos-route-optimization":
        return {
            "solver_kind": "freightos",
            "search": {**COMMON_FREIGHT_SEARCH, "origin_city": "shenzhen", "dest_city": "longbeach", "goods_value": "35000"},
            "quote_id": "QT-2026-0813",
            "verification": {
                "pickup_company": "Dongguan TechParts Manufacturing Co., Ltd",
                "pickup_contact": "Chen Wei",
                "pickup_email": "chenwei@dg-techparts.com",
                "pickup_phone": "+86-769-8888-1234",
                "pickup_address": "No. 56 Industrial Avenue, Chang'an Town",
                "pickup_city": "Dongguan",
                "pickup_state": "Guangdong",
                "pickup_country": "CN",
                "pickup_zip": "523850",
                "delivery_company": "Central US Logistics Hub - TechParts",
                "delivery_contact": "Robert Johnson",
                "delivery_email": "r.johnson@techparts-us.com",
                "delivery_phone": "+1-214-555-0392",
                "delivery_address": "4500 Logistics Parkway",
                "delivery_city": "Dallas",
                "delivery_state": "TX",
                "delivery_country": "US",
                "delivery_zip": "75247",
            },
            "report_filename": "route_analysis.md",
            "report_template": (
                "# Multi-Leg Freight Route Optimization Analysis\n\n"
                "## Optimal Selected Route: D1+O3+L2\n"
                "- **Shipment ID**: __SHIPMENT_ID__\n"
                "- **Ocean Quote ID**: QT-2026-0813 (**Yang Ming Marine**, Ocean Freight $4,500.00)\n"
                "- **Optimal Multi-Leg Total Cost**: **$6,054.50**\n"
                "- **Transit Time Constraint**: Meets the strict **30-day deadline** (27 days total <= 30 days).\n\n"
                "## Candidate Route Evaluation (All 8 Combinations)\n"
                "1. **D1+O1+L1**: Feasible within 30-day deadline, higher all-in cost.\n"
                "2. **D1+O2+L1**: Feasible within 30-day deadline, higher all-in cost.\n"
                "3. **D1+O3+L2**: **Optimal lowest-cost feasible route** at **$6,054.50** (Shenzhen -> Long Beach via Yang Ming Marine QT-2026-0813 + rail/drayage to Dallas).\n"
                "4. **D2+O4+L1**: **Infeasible** — 31 days total transit exceeds the 30-day deadline.\n"
                "5. **D3+O5+L1**: Feasible within 30-day deadline, higher all-in cost.\n"
                "6. **D3+O6+L2**: **Infeasible** — 31 days total transit exceeds the 30-day deadline.\n"
                "7. **D4+O7+L1**: Feasible within 30-day deadline, higher air/express cost.\n"
                "8. **D4+O8+L1**: Feasible within 30-day deadline, higher total cost.\n"
            ),
        }

    return None


def write_shard3_solution(task_id: str, solution_dir: Path) -> bool:
    payload = build_shard3_payload(task_id)
    if payload is None:
        return False
    (solution_dir / "oracle_payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (solution_dir / "oracle_solve.py").write_text(SHARD3_RUNTIME_SOLVER_PY, encoding="utf-8")
    return True
