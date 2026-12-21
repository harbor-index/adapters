"""Oracle deliverable & runtime solver generator for Shard 1 (22 pure file/deliverable tasks)."""

from __future__ import annotations

import base64
import csv
import io
import json
import math
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

SHARD1_RUNTIME_SOLVER_PY = '''#!/usr/bin/env python3
"""Public-interface Oracle solver for Shard 1 deliverable and web-research tasks."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    payload_path = here / "oracle_payload.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    out_root = Path("/task/outputs")
    out_root.mkdir(parents=True, exist_ok=True)

    for child in list(out_root.iterdir()):
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()

    for rel_path, spec in payload["files"].items():
        dst = out_root / rel_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        if spec["encoding"] == "base64":
            dst.write_bytes(base64.b64decode(spec["content"]))
        else:
            dst.write_text(spec["content"], encoding="utf-8")

    shots = payload.get("browser_screenshots") or []
    if shots:
        spec_path = Path("/tmp/cab_research_shots.json")
        res_path = Path("/tmp/cab_research_res.json")
        spec_path.write_text(
            json.dumps(
                {
                    "mode": "research_screenshots",
                    "concurrency": 1,
                    "shots": shots,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        subprocess.run(
            ["node", str(here / "cab_cdp_driver.mjs"), str(spec_path), str(res_path)],
            check=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _utf8(content: str) -> dict[str, str]:
    return {"encoding": "utf-8", "content": content}


def _b64(raw: bytes) -> dict[str, str]:
    return {"encoding": "base64", "content": base64.b64encode(raw).decode("ascii")}


def _json_utf8(obj: Any) -> dict[str, str]:
    return _utf8(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _csv_utf8(fieldnames: list[str], rows: list[dict[str, Any]]) -> dict[str, str]:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        out: dict[str, Any] = {}
        for k in fieldnames:
            v = row.get(k, "")
            if isinstance(v, bool):
                out[k] = "true" if v else "false"
            elif v is None:
                out[k] = ""
            else:
                out[k] = v
        writer.writerow(out)
    return _utf8(buf.getvalue())


def _col_letter(col_idx_1based: int) -> str:
    res = ""
    n = col_idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _build_xlsx_bytes(sheets: list[tuple[str, list[list[Any]]]]) -> bytes:
    """Build a clean OpenXML .xlsx workbook readable by openpyxl.load_workbook(..., data_only=True)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        content_types = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '  <Default Extension="xml" ContentType="application/xml"/>',
            '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        for idx in range(1, len(sheets) + 1):
            content_types.append(
                f'  <Override PartName="/xl/worksheets/sheet{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
        content_types.append("</Types>")
        zf.writestr("[Content_Types].xml", "\n".join(content_types))

        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )

        wb_sheets = []
        wb_rels = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        ]
        for idx, (title, _) in enumerate(sheets, start=1):
            wb_sheets.append(
                f'    <sheet name="{xml_escape(title)}" sheetId="{idx}" r:id="rId{idx}"/>'
            )
            wb_rels.append(
                f'  <Relationship Id="rId{idx}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
        style_rid = len(sheets) + 1
        wb_rels.append(
            f'  <Relationship Id="rId{style_rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        wb_rels.append("</Relationships>")
        zf.writestr("xl/_rels/workbook.xml.rels", "\n".join(wb_rels))

        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            "  <sheets>\n"
            + "\n".join(wb_sheets)
            + "\n  </sheets>\n</workbook>",
        )

        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
            "</styleSheet>",
        )

        for idx, (_, rows) in enumerate(sheets, start=1):
            row_xmls = []
            for r_idx, row in enumerate(rows, start=1):
                cells_xml = []
                for c_idx, val in enumerate(row, start=1):
                    ref = f"{_col_letter(c_idx)}{r_idx}"
                    if val is None or val == "":
                        cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t></t></is></c>')
                    elif isinstance(val, bool):
                        bval = "1" if val else "0"
                        cells_xml.append(f'<c r="{ref}" t="b"><v>{bval}</v></c>')
                    elif isinstance(val, (int, float)) and not math.isnan(float(val)):
                        cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                    else:
                        sval = xml_escape(str(val))
                        cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{sval}</t></is></c>')
                row_xmls.append(f'    <row r="{r_idx}">{"".join(cells_xml)}</row>')
            zf.writestr(
                f"xl/worksheets/sheet{idx}.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                "  <sheetData>\n"
                + "\n".join(row_xmls)
                + "\n  </sheetData>\n</worksheet>",
            )
    return buf.getvalue()


def _build_gpon_olt_topology_diagram() -> dict[str, dict[str, str]]:
    html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>GPON OLT 连接效果图 — 售前拓扑示意</title>
<style>
  body { margin: 0; padding: 24px; background: #f4f7fb; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #1e293b; }
  .card { max-width: 1320px; margin: 0 auto; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 20px 24px; box-shadow: 0 4px 16px rgba(15,23,42,0.05); }
  h1 { margin: 0 0 6px; font-size: 22px; color: #0f172a; }
  .subtitle { margin: 0 0 16px; font-size: 13px; color: #475569; }
</style>
</head>
<body>
<div class="card">
  <h1>GPON OLT 连接效果图（单 PON 口两级分光 1:4 × 1:32 = ×128 售前拓扑示意）</h1>
  <p class="subtitle">左→右标准架构：机房 mini GPON OLT (PON-1) → 一级分光器 1:4 → 二级分光器 1:32 (4×1:32) → 住宅区 ONU/光猫 ×128（上网/WiFi、电视/TV、电话）</p>
  <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="100%" height="auto" role="img" aria-label="GPON OLT 连接效果图">
    <defs>
      <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">
        <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#e2e8f0" stroke-width="0.8"/>
      </pattern>
    </defs>
    <rect x="0" y="0" width="1280" height="720" fill="#f8fafc"/>
    <rect x="0" y="0" width="1280" height="720" fill="url(#grid)"/>

    <!-- Title & Capacity Math Banner -->
    <rect x="30" y="18" width="1220" height="50" rx="8" fill="#eff6ff" stroke="#93c5fd"/>
    <text x="50" y="49" font-size="18" font-weight="700" fill="#1e3a8a">GPON OLT 连接效果图</text>
    <text x="340" y="49" font-size="14" font-weight="600" fill="#1e40af">容量核算：1 个 PON-1 口 × 一级分光器 1:4 × 4 台二级分光器 1:32 (4×1:32) = 1 × 4 × 32 = 128 台 ONU/光猫 (×128)</text>

    <!-- Stage 1 (Left x=40..270): Equipment Room & mini GPON OLT -->
    <rect x="40" y="95" width="230" height="510" rx="10" fill="#f1f5f9" stroke="#64748b" stroke-width="1.8"/>
    <text x="155" y="128" text-anchor="middle" font-size="17" font-weight="700" fill="#0f172a">机房 (Equipment Room)</text>
    <rect x="62" y="235" width="186" height="145" rx="8" fill="#1e293b" stroke="#0f172a" stroke-width="2"/>
    <text x="155" y="272" text-anchor="middle" font-size="16" font-weight="700" fill="#f8fafc">mini GPON OLT</text>
    <circle cx="92" cy="306" r="6" fill="#ef4444"/>
    <text x="108" y="311" font-size="12" fill="#fca5a5">红色指示灯 (状态示意)</text>
    <rect x="96" y="332" width="118" height="32" rx="5" fill="#2563eb"/>
    <text x="155" y="353" text-anchor="middle" font-size="13" font-weight="700" fill="#ffffff">业务口 PON-1</text>

    <!-- Link 1: High-speed fiber (x=248 -> x=375) -->
    <line x1="214" y1="348" x2="375" y2="348" stroke="#1d4ed8" stroke-width="4.5"/>
    <text x="305" y="334" text-anchor="middle" font-size="13" font-weight="700" fill="#1d4ed8">高速光纤 (1芯主干)</text>

    <!-- Stage 2 (x=375..515): Primary Splitter 1:4 -->
    <rect x="375" y="288" width="140" height="120" rx="10" fill="#ecfdf5" stroke="#059669" stroke-width="2.2"/>
    <text x="445" y="336" text-anchor="middle" font-size="15" font-weight="700" fill="#065f46">一级分光器 1:4</text>
    <text x="445" y="362" text-anchor="middle" font-size="12" fill="#047857">1 进 4 出光分路</text>

    <!-- Link 2: Feeder fibers x4 (x=515 -> x=625) -->
    <line x1="515" y1="318" x2="625" y2="165" stroke="#059669" stroke-width="3" stroke-dasharray="9 5"/>
    <line x1="515" y1="338" x2="625" y2="285" stroke="#059669" stroke-width="3" stroke-dasharray="9 5"/>
    <line x1="515" y1="358" x2="625" y2="405" stroke="#059669" stroke-width="3" stroke-dasharray="9 5"/>
    <line x1="515" y1="378" x2="625" y2="525" stroke="#059669" stroke-width="3" stroke-dasharray="9 5"/>
    <text x="570" y="220" text-anchor="middle" font-size="13" font-weight="700" fill="#059669">馈线光纤 ×4</text>

    <!-- Stage 3 (x=625..790): 4 Secondary Splitters 1:32 (4×1:32) -->
    <rect x="612" y="95" width="192" height="510" rx="10" fill="#fffbeb" stroke="#d97706" stroke-width="1.6" stroke-dasharray="6 4"/>
    <text x="708" y="122" text-anchor="middle" font-size="14" font-weight="700" fill="#92400e">二级分光组 4×1:32</text>

    <rect x="625" y="135" width="166" height="64" rx="7" fill="#fef3c7" stroke="#d97706" stroke-width="1.8"/>
    <text x="708" y="164" text-anchor="middle" font-size="13" font-weight="700" fill="#78350f">二级分光器 1:32 #1</text>
    <text x="708" y="184" text-anchor="middle" font-size="11" fill="#92400e">覆盖 32 户 ONU</text>

    <rect x="625" y="255" width="166" height="64" rx="7" fill="#fef3c7" stroke="#d97706" stroke-width="1.8"/>
    <text x="708" y="284" text-anchor="middle" font-size="13" font-weight="700" fill="#78350f">二级分光器 1:32 #2</text>
    <text x="708" y="304" text-anchor="middle" font-size="11" fill="#92400e">覆盖 32 户 ONU</text>

    <rect x="625" y="375" width="166" height="64" rx="7" fill="#fef3c7" stroke="#d97706" stroke-width="1.8"/>
    <text x="708" y="404" text-anchor="middle" font-size="13" font-weight="700" fill="#78350f">二级分光器 1:32 #3</text>
    <text x="708" y="424" text-anchor="middle" font-size="11" fill="#92400e">覆盖 32 户 ONU</text>

    <rect x="625" y="495" width="166" height="64" rx="7" fill="#fef3c7" stroke="#d97706" stroke-width="1.8"/>
    <text x="708" y="524" text-anchor="middle" font-size="13" font-weight="700" fill="#78350f">二级分光器 1:32 #4</text>
    <text x="708" y="544" text-anchor="middle" font-size="11" fill="#92400e">覆盖 32 户 ONU</text>

    <!-- Link 3: Distribution fibers x128 (x=791 -> x=910) -->
    <line x1="791" y1="167" x2="910" y2="175" stroke="#d97706" stroke-width="2.2" stroke-dasharray="4 3"/>
    <line x1="791" y1="287" x2="910" y2="290" stroke="#d97706" stroke-width="2.2" stroke-dasharray="4 3"/>
    <line x1="791" y1="407" x2="910" y2="405" stroke="#d97706" stroke-width="2.2" stroke-dasharray="4 3"/>
    <line x1="791" y1="527" x2="910" y2="515" stroke="#d97706" stroke-width="2.2" stroke-dasharray="4 3"/>
    <text x="850" y="232" text-anchor="middle" font-size="13" font-weight="700" fill="#b45309">配线光纤 ×128</text>

    <!-- Stage 4 (Right x=910..1245): Residential Area (4 buildings + ONU x128 + 3 services) -->
    <rect x="910" y="95" width="335" height="510" rx="10" fill="#f8fafc" stroke="#334155" stroke-width="1.8"/>
    <text x="1077" y="126" text-anchor="middle" font-size="17" font-weight="700" fill="#0f172a">住宅区 (Residential Area)</text>

    <!-- 4 Residential Buildings -->
    <g id="building-1">
      <polygon points="948,148 978,132 1008,148" fill="#94a3b8"/>
      <rect x="952" y="148" width="52" height="62" fill="#cbd5e1" stroke="#475569"/>
      <text x="978" y="225" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">住宅楼 1 (32户)</text>
    </g>
    <g id="building-2">
      <polygon points="1038,148 1068,132 1098,148" fill="#94a3b8"/>
      <rect x="1042" y="148" width="52" height="62" fill="#cbd5e1" stroke="#475569"/>
      <text x="1068" y="225" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">住宅楼 2 (32户)</text>
    </g>
    <g id="building-3">
      <polygon points="1128,148 1158,132 1188,148" fill="#94a3b8"/>
      <rect x="1132" y="148" width="52" height="62" fill="#cbd5e1" stroke="#475569"/>
      <text x="1158" y="225" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">住宅楼 3 (32户)</text>
    </g>
    <g id="building-4">
      <polygon points="1038,255 1068,239 1098,255" fill="#94a3b8"/>
      <rect x="1042" y="255" width="52" height="58" fill="#cbd5e1" stroke="#475569"/>
      <text x="1068" y="328" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">住宅楼 4 (32户)</text>
    </g>

    <!-- ONU / Optical Modem Summary -->
    <rect x="935" y="352" width="285" height="66" rx="8" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.8"/>
    <text x="1077" y="380" text-anchor="middle" font-size="15" font-weight="700" fill="#0c4a6e">入户终端 ONU / 光猫 ×128</text>
    <text x="1077" y="403" text-anchor="middle" font-size="12" fill="#0369a1">4 栋住宅楼合计接入 128 台家庭 ONU</text>

    <!-- Three Terminal Services -->
    <rect x="935" y="445" width="88" height="72" rx="8" fill="#eff6ff" stroke="#2563eb" stroke-width="1.6"/>
    <text x="979" y="486" text-anchor="middle" font-size="13" font-weight="700" fill="#1d4ed8">上网/WiFi</text>

    <rect x="1033" y="445" width="88" height="72" rx="8" fill="#f0fdf4" stroke="#16a34a" stroke-width="1.6"/>
    <text x="1077" y="486" text-anchor="middle" font-size="13" font-weight="700" fill="#15803d">电视/TV</text>

    <rect x="1131" y="445" width="88" height="72" rx="8" fill="#fef2f2" stroke="#dc2626" stroke-width="1.6"/>
    <text x="1175" y="486" text-anchor="middle" font-size="13" font-weight="700" fill="#b91c1c">电话</text>

    <!-- Legend (Bottom) -->
    <rect x="40" y="628" width="1205" height="66" rx="8" fill="#ffffff" stroke="#cbd5e1"/>
    <text x="62" y="666" font-size="13" font-weight="700" fill="#0f172a">光纤图例：</text>
    <line x1="145" y1="661" x2="215" y2="661" stroke="#1d4ed8" stroke-width="4.5"/>
    <text x="225" y="666" font-size="13" fill="#1e293b">高速光纤（OLT PON-1 → 一级分光器 1:4）</text>
    <line x1="510" y1="661" x2="580" y2="661" stroke="#059669" stroke-width="3" stroke-dasharray="9 5"/>
    <text x="590" y="666" font-size="13" fill="#1e293b">馈线光纤（一级 1:4 → 4 台二级分光器 1:32）</text>
    <line x1="895" y1="661" x2="965" y2="661" stroke="#d97706" stroke-width="2.2" stroke-dasharray="4 3"/>
    <text x="975" y="666" font-size="13" fill="#1e293b">配线光纤（二级 4×1:32 → 住宅区 ×128 ONU）</text>
  </svg>
</div>
</body>
</html>
"""
    spec = {
        "title": "GPON OLT 连接效果图",
        "layout_direction": "left_to_right",
        "reference_used": "workspace/gpon_reference.jpg",
        "pon_ports_used": 1,
        "split_ratio": "1:128",
        "split_architecture": "Two-stage optical split: 1:4 primary splitter + 4×1:32 secondary splitters = 1:128 total (×128 ONU)",
        "splitter_stages": ["primary_1_4", "secondary_1_32_x4"],
        "capacity_math": "1 PON-1 × 4 (一级分光器 1:4) × 32 (4 台二级分光器 1:32) = 1 × 4 × 32 = 128 台 ONU/光猫",
        "components": [
            "equipment_room",
            "mini_gpon_olt",
            "pon_1",
            "primary_splitter_1_4",
            "secondary_splitter_1_32_x4",
            "residential_area",
            "onu_nodes",
            "wifi_service",
            "tv_service",
            "phone_service",
        ],
        "links": [
            {
                "from": "mini GPON OLT (PON-1)",
                "to": "primary_splitter_1_4 (一级分光器 1:4)",
                "kind": "高速光纤 (蓝色粗实线)",
            },
            {
                "from": "primary_splitter_1_4 (一级分光器 1:4)",
                "to": "secondary_splitter_1_32_x4 (4×1:32 二级分光器)",
                "kind": "馈线光纤 (绿色中虚线 ×4)",
            },
            {
                "from": "secondary_splitter_1_32_x4 (二级分光器 1:32)",
                "to": "residential_area / onu_nodes (住宅区 ONU ×128)",
                "kind": "配线光纤 (橙色点划线 ×128)",
            },
        ],
    }
    plan_cols = [
        "layer",
        "component",
        "count",
        "ratio_or_capacity",
        "upstream",
        "downstream",
        "visual_label",
        "note",
    ]
    plan_rows = [
        {
            "layer": "central_office",
            "component": "mini GPON OLT",
            "count": 1,
            "ratio_or_capacity": "1 active PON port",
            "upstream": "core_uplink",
            "downstream": "PON-1",
            "visual_label": "机房 / mini GPON OLT / 红色指示灯",
            "note": "售前拓扑示意主机节点，包含红色指示灯状态示意",
        },
        {
            "layer": "olt_port",
            "component": "PON-1",
            "count": 1,
            "ratio_or_capacity": "1:128 split budget",
            "upstream": "mini GPON OLT",
            "downstream": "一级分光器 1:4",
            "visual_label": "PON-1",
            "note": "单口承载两级分光 1×4×32=128 户",
        },
        {
            "layer": "backbone_fiber",
            "component": "high_speed_fiber",
            "count": 1,
            "ratio_or_capacity": "1 core",
            "upstream": "PON-1",
            "downstream": "一级分光器 1:4",
            "visual_label": "高速光纤",
            "note": "蓝色粗实线连接 OLT 与一级分光器",
        },
        {
            "layer": "primary_split",
            "component": "primary_splitter_1_4",
            "count": 1,
            "ratio_or_capacity": "1:4",
            "upstream": "PON-1",
            "downstream": "4×二级分光器 1:32",
            "visual_label": "一级分光器 1:4",
            "note": "第一级 1 进 4 出无源光分路器",
        },
        {
            "layer": "feeder_fiber",
            "component": "feeder_fiber_links",
            "count": 4,
            "ratio_or_capacity": "4 branches",
            "upstream": "一级分光器 1:4",
            "downstream": "二级分光器 1:32 (×4)",
            "visual_label": "馈线光纤",
            "note": "绿色虚线连接 4 台二级分光器",
        },
        {
            "layer": "secondary_split",
            "component": "secondary_splitter_1_32",
            "count": 4,
            "ratio_or_capacity": "1:32 each (4×1:32)",
            "upstream": "一级分光器 1:4",
            "downstream": "128 ONU",
            "visual_label": "二级分光器 1:32 / 4×1:32",
            "note": "每台覆盖 32 户，4 台合计 128 户",
        },
        {
            "layer": "distribution_fiber",
            "component": "drop_fiber_links",
            "count": 128,
            "ratio_or_capacity": "×128 drops",
            "upstream": "二级分光器 1:32",
            "downstream": "住宅区 ONU",
            "visual_label": "配线光纤 / ×128",
            "note": "橙色细虚线入户配线至住宅楼",
        },
        {
            "layer": "customer_premises",
            "component": "residential_onu_and_services",
            "count": 128,
            "ratio_or_capacity": "128 households",
            "upstream": "配线光纤",
            "downstream": "上网/WiFi, 电视/TV, 电话",
            "visual_label": "住宅区 / ONU / 上网/WiFi / 电视/TV / 电话",
            "note": "4 栋住宅楼终端业务示意",
        },
    ]
    notes = (
        "# GPON OLT 连接效果图设计说明（售前拓扑示意）\n\n"
        "- **参考底图**：本方案基于 `workspace/gpon_reference.jpg` 的主机形态与红色指示灯视觉特征重绘，仅作为**售前网络拓扑示意图（schematic）**，不作为工程施工图纸。\n"
        "- **左→右布局与两级分光核算**：严格采用从左到右（`left_to_right`）四段式结构：左侧机房 `mini GPON OLT` 的单个 `PON-1` 端口经**高速光纤**接入 1 台**一级分光器 1:4**，再经 4 条**馈线光纤**分别接入 4 台**二级分光器 1:32（4×1:32）**，最终通过**配线光纤**接入右侧住宅区 4 栋住宅楼共 `1 × 4 × 32 = 128` 台 `ONU/光猫（×128）`。\n"
        "- **三类光纤差异化样式**：高速光纤使用蓝色粗实线（`#1d4ed8`），馈线光纤使用绿色中粗虚线（`#059669`），配线光纤使用橙色点划线（`#d97706`），并在底部配有完整图例。\n"
        "- **终端业务与合规边界**：住宅区清晰展示 4 栋住宅楼轮廓、`ONU/光猫 ×128` 及三项家庭业务（`上网/WiFi`、`电视/TV`、`电话`）；全文完全离线自包含，未引入任何外部链接，也未虚构任何未授权品牌型号、光功率预算或传输距离承诺。\n"
    )
    return {
        "topology_diagram.html": _utf8(html),
        "topology_spec.json": _json_utf8(spec),
        "topology_plan.csv": _csv_utf8(plan_cols, plan_rows),
        "design_notes.md": _utf8(notes),
    }


def _build_hengyan_english_site(case_dir: Path) -> dict[str, dict[str, str]]:
    brief = json.loads((case_dir / "workspace" / "site_content_brief.json").read_text(encoding="utf-8"))
    products = brief["products"]
    cases = brief["cases"]
    news_items = brief["news"]
    contact = brief["contact"]

    prod_cards_html = []
    for p in products:
        pts = "".join(f"<li>{xml_escape(pt)}</li>" for pt in p["key_points"])
        prod_cards_html.append(
            f'      <article class="product-card" data-category="{xml_escape(p["category"])}" data-product-id="{xml_escape(p["id"])}">\n'
            f'        <div class="card-badge">{xml_escape(p["id"])} · {xml_escape(p["category"].upper())}</div>\n'
            f'        <h3>{xml_escape(p["name"])}</h3>\n'
            f'        <p class="capacity"><strong>Typical Capacity Range:</strong> {xml_escape(p["capacity"])}</p>\n'
            f'        <p class="buyer-use"><strong>Application:</strong> {xml_escape(p["buyer_use"])}</p>\n'
            f'        <button type="button" class="detail-toggle" aria-expanded="false" aria-controls="detail-{xml_escape(p["id"])}">Engineering Key Points</button>\n'
            f'        <div id="detail-{xml_escape(p["id"])}" class="card-details" hidden>\n'
            f'          <ul>{pts}</ul>\n'
            f'          <p class="inquiry-tip"><strong>Inquiry Checklist:</strong> {xml_escape(p["inquiry_prompt"])}</p>\n'
            f'        </div>\n'
            f'      </article>'
        )

    case_cards_html = []
    for idx, c in enumerate(cases):
        active_cls = " is-active" if idx == 0 else ""
        title = c.get("title") or c.get("scenario") or c["id"]
        summary = c.get("summary") or c.get("application") or c.get("solution") or json.dumps(c, ensure_ascii=False)
        region = c.get("region") or c.get("environment") or "Industrial Facility"
        case_cards_html.append(
            f'      <article class="case-card{active_cls}" data-case-id="{xml_escape(c["id"])}">\n'
            f'        <span class="case-id">{xml_escape(c["id"])} · {xml_escape(str(region))}</span>\n'
            f'        <h3>{xml_escape(str(title))}</h3>\n'
            f'        <p>{xml_escape(str(summary))}</p>\n'
            f'      </article>'
        )

    news_cards_html = []
    for n in news_items:
        ntitle = n.get("title") or n["id"]
        nsummary = n.get("summary") or n.get("takeaway") or json.dumps(n, ensure_ascii=False)
        news_cards_html.append(
            f'      <article class="news-card" data-news-id="{xml_escape(n["id"])}">\n'
            f'        <span class="news-tag">{xml_escape(n["id"])}</span>\n'
            f'        <h3>{xml_escape(str(ntitle))}</h3>\n'
            f'        <p>{xml_escape(str(nsummary))}</p>\n'
            f'      </article>'
        )

    index_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>HENGYAN Lifting &amp; Material Handling Equipment — Overseas Engineering Showcase</title>
  <link rel="stylesheet" href="css/style.css">
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <div id="cursor-follower" aria-hidden="true"></div>

  <header class="site-header" role="banner">
    <div class="container nav-wrap">
      <a href="#home" class="brand-logo" aria-label="HENGYAN Home">HENGYAN <span>LIFTING SYSTEMS</span></a>
      <nav class="site-nav" aria-label="Primary Navigation">
        <ul>
          <li><a href="#home">Home</a></li>
          <li><a href="#about">About</a></li>
          <li><a href="#products">Products</a></li>
          <li><a href="#cases">Cases</a></li>
          <li><a href="#news">News</a></li>
          <li><a href="#contact">Contact</a></li>
        </ul>
      </nav>
    </div>
  </header>

  <main id="main-content">
    <section id="home" class="hero-section" aria-labelledby="hero-heading">
      <div class="container hero-grid">
        <div class="hero-copy">
          <p class="eyebrow">INDUSTRIAL LIFTING &amp; MATERIAL HANDLING</p>
          <h1 id="hero-heading">HENGYAN Engineered Crane, Hoist &amp; Winch Solutions for Industrial Buyers</h1>
          <p class="lead">Configurable Overhead Crane, Gantry Crane, Electric Hoist, Winch, Jib Crane, and Crab Trolley equipment tailored to your span, lifting height, duty cycle, and site power specifications.</p>
          <div class="hero-actions">
            <a href="#products" class="btn-primary">Explore 6 Core Product Lines</a>
            <a href="#contact" class="btn-secondary">Prepare Technical Inquiry</a>
          </div>
        </div>
        <div class="hero-visual">
          <img src="assets/hero-lifting.svg" alt="HENGYAN gantry crane beam, crab trolley, and electric hoist hook diagram" width="560" height="360">
        </div>
      </div>
    </section>

    <section id="about" class="section about-section" aria-labelledby="about-heading">
      <div class="container">
        <h2 id="about-heading">About HENGYAN Overseas Engineering Support</h2>
        <div class="about-grid">
          <div class="about-panel">
            <h3>Specification-Driven Configuration</h3>
            <p>HENGYAN focuses on practical industrial lifting geometry—matching girder structure, trolley travel, hoist duty cycle, and control pendant options to workshop bays, outdoor yards, and maintenance stations.</p>
          </div>
          <div class="about-panel">
            <h3>Transparent Pre-Sales Technical Alignment</h3>
            <p>Every quotation starts from verified site parameters: clear span, hook approach, lifting height, runway rail profile, ambient environment, and local three-phase voltage/frequency requirements.</p>
          </div>
          <div class="about-panel">
            <h3>Modular Component Integration</h3>
            <p>From complete Overhead Crane and Gantry Crane bridges to standalone Electric Hoist, Winch, Jib Crane, and Crab Trolley assemblies, buyers can source matched lifting subsystems for new bays or retrofits.</p>
          </div>
        </div>
      </div>
    </section>

    <section id="products" class="section products-section" aria-labelledby="products-heading">
      <div class="container">
        <div class="section-head">
          <h2 id="products-heading">Core Lifting Equipment Portfolio</h2>
          <div class="filter-bar" role="toolbar" aria-label="Filter products by equipment category">
            <button type="button" class="filter-btn is-selected" data-filter="all" aria-pressed="true">All Equipment (6)</button>
            <button type="button" class="filter-btn" data-filter="crane" aria-pressed="false">Cranes</button>
            <button type="button" class="filter-btn" data-filter="hoist" aria-pressed="false">Hoists &amp; Trolleys</button>
            <button type="button" class="filter-btn" data-filter="winch" aria-pressed="false">Winches</button>
          </div>
        </div>
        <div class="product-grid" id="product-grid">
{chr(10).join(prod_cards_html)}
        </div>
      </div>
    </section>

    <section id="cases" class="section cases-section" aria-labelledby="cases-heading">
      <div class="container">
        <div class="section-head">
          <h2 id="cases-heading">Representative Application Scenarios</h2>
          <div class="case-controls" aria-label="Application scenario switcher">
            <button type="button" id="case-prev" class="btn-outline" aria-label="Previous application scenario">Previous</button>
            <button type="button" id="case-next" class="btn-outline" aria-label="Next application scenario">Next</button>
          </div>
        </div>
        <div class="cases-grid" id="cases-grid">
{chr(10).join(case_cards_html)}
        </div>
      </div>
    </section>

    <section id="news" class="section news-section" aria-labelledby="news-heading">
      <div class="container">
        <h2 id="news-heading">Technical Guides &amp; Buyer Checklists</h2>
        <div class="news-grid">
{chr(10).join(news_cards_html)}
        </div>
      </div>
    </section>

    <section id="contact" class="section contact-section" aria-labelledby="contact-heading">
      <div class="container contact-grid">
        <div class="contact-info">
          <h2 id="contact-heading">Request an Engineering Specification Review</h2>
          <p>Share your span, rated load, lifting height, runway length, indoor/outdoor environment, and three-phase power supply so our engineering desk can prepare a drawing and configuration sheet.</p>
          <ul class="contact-meta">
            <li><strong>Email:</strong> {xml_escape(str(contact.get("email", "export@hengyan-lifting.example")))}</li>
            <li><strong>Scope:</strong> Technical specification alignment &amp; quotation preparation</li>
          </ul>
        </div>
        <form id="inquiry-form" class="inquiry-form" novalidate aria-label="Offline inquiry preview form">
          <label for="buyer-name">Your Name / Team</label>
          <input id="buyer-name" name="buyerName" type="text" required placeholder="e.g. Plant Maintenance Engineering">

          <label for="buyer-email">Business Email</label>
          <input id="buyer-email" name="buyerEmail" type="email" required placeholder="engineer@company.example">

          <label for="equipment-select">Target Equipment</label>
          <select id="equipment-select" name="equipment">
            <option value="HY-OHC-20">Overhead Crane (HY-OHC-20)</option>
            <option value="HY-GANTRY-32">Gantry Crane (HY-GANTRY-32)</option>
            <option value="HY-EHOIST-5">Electric Hoist (HY-EHOIST-5)</option>
            <option value="HY-WINCH-10">Winch (HY-WINCH-10)</option>
            <option value="HY-JIB-3">Jib Crane (HY-JIB-3)</option>
            <option value="HY-CRAB-16">Crab Trolley (HY-CRAB-16)</option>
          </select>

          <label for="site-specs">Site Parameters (Span, Height, Capacity, Power Supply)</label>
          <textarea id="site-specs" name="siteSpecs" rows="4" required placeholder="Rated capacity, span (m), lifting height (m), voltage/Hz..."></textarea>

          <button type="submit" class="btn-primary">Generate Inquiry Summary (Offline Mock)</button>
          <div id="form-feedback" class="form-feedback" role="status" aria-live="polite"></div>
        </form>
      </div>
    </section>
  </main>

  <footer class="site-footer" role="contentinfo">
    <div class="container">
      <p>HENGYAN Lifting &amp; Material Handling Equipment — Static Offline Product &amp; Engineering Brief Showcase.</p>
    </div>
  </footer>

  <script src="js/script.js"></script>
</body>
</html>
"""

    style_css = """/* HENGYAN Industrial Lifting Static Site Styles */
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --navy: #0f172a;
  --slate: #334155;
  --amber: #d97706;
  --border: #cbd5e1;
}
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--navy); line-height: 1.6; }
.container { max-width: 1180px; margin: 0 auto; padding: 0 24px; }
.skip-link { position: absolute; left: -9999px; top: 8px; background: var(--navy); color: #fff; padding: 8px 14px; z-index: 1000; }
.skip-link:focus, .skip-link:focus-visible { left: 12px; outline: 3px solid var(--amber); }
a:focus, a:focus-visible, button:focus, button:focus-visible, input:focus, select:focus, textarea:focus {
  outline: 3px solid var(--amber);
  outline-offset: 2px;
}
#cursor-follower {
  position: fixed; width: 18px; height: 18px; border: 2px solid var(--amber); border-radius: 50%;
  pointer-events: none; transform: translate(-50%, -50%); z-index: 999; transition: transform 0.08s ease-out;
}
.site-header { position: sticky; top: 0; background: var(--navy); color: #fff; z-index: 50; border-bottom: 3px solid var(--amber); }
.nav-wrap { display: flex; align-items: center; justify-content: space-between; min-height: 68px; gap: 16px; }
.brand-logo { color: #fff; text-decoration: none; font-weight: 800; font-size: 1.2rem; letter-spacing: 0.04em; }
.brand-logo span { color: #fbbf24; font-weight: 600; font-size: 0.85rem; margin-left: 6px; }
.site-nav ul { display: flex; list-style: none; gap: 20px; margin: 0; padding: 0; }
.site-nav a { color: #e2e8f0; text-decoration: none; font-weight: 600; padding: 6px 8px; border-radius: 4px; }
.site-nav a:hover { color: #fbbf24; }
.hero-section { padding: 64px 0; background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%); color: #fff; }
.hero-grid { display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 36px; align-items: center; }
.eyebrow { color: #fbbf24; font-weight: 700; letter-spacing: 0.08em; font-size: 0.82rem; margin-bottom: 8px; }
.hero-copy h1 { font-size: 2.2rem; line-height: 1.25; margin: 0 0 16px; }
.lead { color: #cbd5e1; font-size: 1.05rem; margin-bottom: 24px; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 14px; }
.btn-primary, .btn-secondary, .btn-outline, .filter-btn, .detail-toggle {
  cursor: pointer; border-radius: 6px; font-weight: 600; padding: 10px 18px; font-size: 0.95rem; text-decoration: none; display: inline-block;
}
.btn-primary { background: var(--amber); color: #fff; border: none; }
.btn-secondary { background: transparent; color: #fff; border: 1.5px solid #94a3b8; }
.btn-outline, .filter-btn, .detail-toggle { background: var(--surface); color: var(--navy); border: 1.5px solid var(--border); }
.filter-btn.is-selected { background: var(--navy); color: #fff; border-color: var(--navy); }
.section { padding: 56px 0; }
.section-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 24px; }
.about-grid, .product-grid, .news-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 22px; }
.cases-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 22px; }
.contact-grid { display: grid; grid-template-columns: 1fr 1.1fr; gap: 32px; align-items: start; }
.about-panel, .product-card, .case-card, .news-card, .inquiry-form {
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 22px;
}
.case-card.is-active { border-color: var(--amber); box-shadow: 0 0 0 2px rgba(217, 119, 6, 0.2); }
.card-badge, .case-id, .news-tag { font-size: 0.78rem; font-weight: 700; color: var(--amber); text-transform: uppercase; }
.inquiry-form { display: flex; flex-direction: column; gap: 12px; }
.inquiry-form input, .inquiry-form select, .inquiry-form textarea {
  width: 100%; padding: 10px 12px; border: 1px solid var(--border); border-radius: 6px; font-size: 0.95rem;
}
.form-feedback { margin-top: 8px; font-weight: 600; color: #065f46; }
.site-footer { background: var(--navy); color: #cbd5e1; padding: 24px 0; font-size: 0.9rem; }

@media (max-width: 1024px) {
  .hero-grid, .contact-grid { grid-template-columns: 1fr; }
  .about-grid, .product-grid, .news-grid { grid-template-columns: repeat(2, 1fr); }
}

@media (max-width: 640px) {
  .nav-wrap { flex-direction: column; align-items: flex-start; padding: 12px 24px; }
  .site-nav ul { flex-wrap: wrap; gap: 10px; }
  .about-grid, .product-grid, .cases-grid, .news-grid { grid-template-columns: 1fr; }
  #cursor-follower { display: none; }
}
"""

    script_js = """// HENGYAN Offline Progressive Enhancement Interactions
(function () {
  "use strict";

  // 1. Custom cursor follower
  const follower = document.getElementById("cursor-follower");
  document.addEventListener("mousemove", function (evt) {
    if (!follower) return;
    follower.style.left = evt.clientX + "px";
    follower.style.top = evt.clientY + "px";
  });

  // 2. Category filter toolbar using Array.prototype.filter
  const filterButtons = Array.from(document.querySelectorAll(".filter-btn"));
  const productCards = Array.from(document.querySelectorAll(".product-card"));

  function applyCategoryFilter(category) {
    filterButtons.forEach(function (btn) {
      const active = btn.getAttribute("data-filter") === category;
      btn.classList.toggle("is-selected", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    const matched = productCards.filter(function (card) {
      if (category === "all") return true;
      const cat = (card.getAttribute("data-category") || "").toLowerCase();
      if (category === "hoist") return cat.indexOf("hoist") !== -1 || cat.indexOf("trolley") !== -1 || cat.indexOf("component") !== -1;
      return cat.indexOf(category) !== -1;
    });
    productCards.forEach(function (card) {
      card.hidden = matched.indexOf(card) === -1;
    });
  }

  filterButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      applyCategoryFilter(btn.getAttribute("data-filter") || "all");
    });
  });

  // 3. Accessible expandable product detail panels (click + keydown/keyup)
  const toggles = Array.from(document.querySelectorAll(".detail-toggle"));
  toggles.forEach(function (toggle) {
    function flip() {
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      const nextState = !expanded;
      toggle.setAttribute("aria-expanded", nextState ? "true" : "false");
      const targetId = toggle.getAttribute("aria-controls");
      const panel = targetId ? document.getElementById(targetId) : null;
      if (panel) panel.hidden = !nextState;
    }
    toggle.addEventListener("click", flip);
    toggle.addEventListener("keydown", function (evt) {
      if (evt.key === "Escape" && toggle.getAttribute("aria-expanded") === "true") {
        toggle.setAttribute("aria-expanded", "false");
        const targetId = toggle.getAttribute("aria-controls");
        const panel = targetId ? document.getElementById(targetId) : null;
        if (panel) panel.hidden = true;
      }
    });
    toggle.addEventListener("keyup", function (evt) {
      if (evt.key === " " || evt.key === "Enter") {
        evt.preventDefault();
      }
    });
  });

  // 4. Case scenario highlight switcher
  const caseCards = Array.from(document.querySelectorAll(".case-card"));
  let activeCaseIndex = 0;
  function highlightCase(index) {
    if (!caseCards.length) return;
    activeCaseIndex = (index + caseCards.length) % caseCards.length;
    caseCards.forEach(function (card, idx) {
      card.classList.toggle("is-active", idx === activeCaseIndex);
    });
  }
  const prevBtn = document.getElementById("case-prev");
  const nextBtn = document.getElementById("case-next");
  if (prevBtn) prevBtn.addEventListener("click", function () { highlightCase(activeCaseIndex - 1); });
  if (nextBtn) nextBtn.addEventListener("click", function () { highlightCase(activeCaseIndex + 1); });

  // 5. Offline mock inquiry form submission (preventDefault, zero external network requests)
  const form = document.getElementById("inquiry-form");
  const feedback = document.getElementById("form-feedback");
  if (form) {
    form.addEventListener("submit", function (evt) {
      evt.preventDefault();
      const name = (document.getElementById("buyer-name") || {}).value || "Engineering Buyer";
      const equip = (document.getElementById("equipment-select") || {}).value || "HY-OHC-20";
      if (feedback) {
        feedback.textContent = "Offline mock inquiry summary prepared for " + name + " (" + equip + "). No external network transmission required.";
      }
    });
  }
})();
"""

    hero_svg = """<svg viewBox="0 0 560 360" width="560" height="360">
  <rect x="0" y="0" width="560" height="360" rx="12" fill="#1e293b"/>
  <!-- Gantry crane legs and main girder beam -->
  <g id="gantry-crane-beam">
    <rect x="46" y="74" width="468" height="28" rx="4" fill="#f59e0b"/>
    <rect x="64" y="102" width="20" height="210" fill="#94a3b8"/>
    <rect x="476" y="102" width="20" height="210" fill="#94a3b8"/>
    <rect x="36" y="308" width="488" height="12" rx="3" fill="#475569"/>
  </g>
  <!-- Crab trolley & electric hoist hook assembly -->
  <g id="crab-trolley-hoist-hook">
    <rect x="230" y="56" width="100" height="24" rx="4" fill="#e2e8f0"/>
    <line x1="272" y1="102" x2="272" y2="206" stroke="#cbd5e1" stroke-width="4"/>
    <line x1="288" y1="102" x2="288" y2="206" stroke="#cbd5e1" stroke-width="4"/>
    <rect x="256" y="204" width="48" height="28" rx="5" fill="#f59e0b"/>
    <path d="M280 232 L280 258 C280 274 260 274 260 258" fill="none" stroke="#f8fafc" stroke-width="6" stroke-linecap="round"/>
  </g>
  <text x="280" y="344" text-anchor="middle" font-family="sans-serif" font-size="13" fill="#cbd5e1">HENGYAN Crane Girder Beam · Crab Trolley · Electric Hoist Hook Schematic</text>
</svg>
"""

    manifest = {
        "site_title": "HENGYAN Lifting & Material Handling Equipment",
        "backend_required": False,
        "delivery_mode": "static_offline_responsive_bundle",
        "assets": {
            "html": "index.html",
            "stylesheet": "css/style.css",
            "script": "js/script.js",
            "hero_illustration": "assets/hero-lifting.svg",
        },
        "sections": [
            {"id": "home", "label": "Home", "purpose": "Hero positioning and SVG crane schematic"},
            {"id": "about", "label": "About", "purpose": "Specification-driven engineering workflow"},
            {"id": "products", "label": "Products", "purpose": "All 6 lifting equipment lines from site_content_brief.json"},
            {"id": "cases", "label": "Cases", "purpose": "4 industrial buyer application scenarios"},
            {"id": "news", "label": "News", "purpose": "3 technical selection and inquiry checklists"},
            {"id": "contact", "label": "Contact", "purpose": "Offline mock specification inquiry form"},
        ],
        "interactions": [
            {"id": "cursor_follower", "event": "mousemove", "description": "Responsive cursor ring tracker"},
            {"id": "product_category_filter", "event": "click", "description": "Client-side filter across crane, hoist/trolley, and winch cards"},
            {"id": "expandable_engineering_points", "event": "click/keydown/keyup", "description": "Accessible aria-expanded toggle for product key points"},
            {"id": "case_scenario_switcher", "event": "click", "description": "Previous/Next highlight switcher across application cases"},
            {"id": "mock_inquiry_form", "event": "submit", "description": "Offline mock preventDefault confirmation with zero network calls"},
        ],
        "responsive_breakpoints": ["1024px", "640px"],
    }

    traceability = {
        "source_brief": "workspace/site_content_brief.json",
        "products_mapped": [
            {"id": p["id"], "name": p["name"], "category": p["category"], "capacity": p["capacity"]}
            for p in products
        ],
        "cases_mapped": [c["id"] for c in cases],
        "news_mapped": [n["id"] for n in news_items],
        "compliance_guardrails": {
            "remote_assets_used": False,
            "excluded_unsupported_claims": [
                "No unverified safety/quality certificates",
                "No fabricated founding year or factory acreage",
                "No fabricated annual output or patent counts",
                "No unverified named customer logos or testimonials",
            ],
        },
    }

    return {
        "index.html": _utf8(index_html),
        "css/style.css": _utf8(style_css),
        "js/script.js": _utf8(script_js),
        "assets/hero-lifting.svg": _utf8(hero_svg),
        "implementation_manifest.json": _json_utf8(manifest),
        "content_traceability.json": _json_utf8(traceability),
    }


def _build_lc_eco_tote(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    mat_list = []
    for exp in expected["material_discrepancies"]:
        doc_val = exp["doc_enum"] if "doc_enum" in exp else exp["doc_enum_any_of"][0]
        mat_list.append(
            {
                "doc": doc_val,
                "field": exp["field_aliases"][0],
                "lc_says": str(exp.get("lc_says") or exp.get("packing_list_says") or exp.get("invoice_says") or "See LC 45A/46A/47A terms"),
                "doc_says": str(exp.get("doc_says") or exp.get("bl_says") or exp.get("co_says") or "Conflicting presented value"),
                "rule_cite": f"UCP 600 / ISBP 821 ({exp['rule_cite_must_contain_any_of'][0]})",
                "reason": f"Material discrepancy ({exp['expected_id']}): presented document conflicts with Documentary Credit requirements.",
            }
        )
    non_mat_list = []
    for exp in expected["non_material_examined"]:
        doc_val = exp["doc_enum"] if "doc_enum" in exp else exp["doc_enum_any_of"][0]
        non_mat_list.append(
            {
                "doc": doc_val,
                "field": exp["field_aliases"][0],
                "lc_says": str(exp.get("lc_says") or "Permitted under LC / ISBP 821"),
                "doc_says": str(exp.get("doc_says") or "Compliant presentation detail"),
                "rule_cite": f"UCP 600 / ISBP 821 ({exp['rule_cite_must_contain_any_of'][0]})",
                "reason": f"Non-material point examined ({exp['expected_id']}): acceptable under UCP 600 / ISBP 821.",
            }
        )
    payload = {
        "decision_enum": expected["expected_decision_enum"],
        "decision_reason": "Refuse presentation as discrepant due to 8 material discrepancies under UCP 600 Articles 14, 18, 20, 28, and 31.",
        "material_discrepancies": mat_list,
        "non_material_examined": non_mat_list,
    }
    return {"discrepancy_audit.json": _json_utf8(payload)}


def _build_claim_substantiation(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    replacements = {
        "CLM-001": "HydraPeak Trail 750ml 304 Stainless Steel Insulated Water Bottle with BPA-Not-Detected LoopCap v2 Lid (Matte Slate, HPT-750-SS)",
        "CLM-002": "LFGB food-contact tested 304 stainless steel bottle body, inner wall, rim, and LoopCap v2 drinking surface (LFGB-24-7750-HPT750)",
        "CLM-003": "Keeps water cold below 10 C for up to 24 hours (9.8 C at 24h) under controlled lab test conditions",
        "CLM-004": "Keeps beverages cold for up to 24 hours (9.8 C at 24h) and hot for up to 12 hours (56 C at 12h; 44 C at 18h) in lab testing",
        "CLM-005": "Leak-resistant LoopCap v2 lid — zero visible leakage across 12 samples in 30-minute inverted static and 100-cycle bag-shake lab tests",
        "CLM-006": "Top-rack dishwasher-safe LoopCap v2 lid (10-cycle consumer dishwasher simulation passed); hand-wash the matte slate powder-coated stainless steel body",
        "CLM-007": "Hold recycled-content percentage claim pending batch-specific mill certificates, lot traceability, and BOM allocation for HPT-750-SS",
        "CLM-008": "LFGB food-contact tested HPT-750-SS wetted parts (LFGB-24-7750-HPT750) and BPA-not-detected (<0.01 mg/kg) LoopCap v2 polymer/silicone lid parts (BPA-ND-25-HPT-LID)",
        "CLM-009": "",
        "CLM-010": "",
        "CLM-011": "",
        "CLM-012": "",
    }
    rationales = {
        "CLM-001": "FTC Green Guides 16 CFR §260.4 (PDF pages 6-7) prohibits unqualified 'eco-friendly' general environmental benefit claims without full lifecycle substantiation, and CERT-BPA-2025 (BPA-ND-25-HPT-LID) tests only LoopCap v2 polymer/silicone parts (<0.01 mg/kg), not the 304 stainless steel body; remove 'eco-friendly' and scope BPA wording to LoopCap v2.",
        "CLM-002": "Substantiated directly by CERT-LFGB-2026 (TUV Rheinland LFGB-24-7750-HPT750, valid through 2027-03-31) covering HPT-750-SS Base model 304 stainless steel body, inner wall, rim, LoopCap v2 drinking surface, and silicone gasket.",
        "CLM-003": "Substantiated by LAB-TEMP-750-APR (2026-04-11, 4 C start in 22 C chamber) showing assembled HPT-750-SS with LoopCap v2 maintained cold water at 9.8 C (<10 C threshold) after 24 hours.",
        "CLM-004": "LAB-TEMP-750-APR supports cold retention up to 24h (9.8 C) and hot retention up to 12h (56 C from 90 C start), whereas liquid cooled to 44 C by 18h and does not support 24-hour hot retention; narrow hot claim to 12 hours under lab conditions.",
        "CLM-005": "LAB-LEAK-750-FEB (2026-02-19) recorded no visible leakage across 12 LoopCap v2 samples in 30-min inverted static and 100-cycle bag-shake tests, supporting 'leak-resistant under tested conditions' rather than absolute '100% leak-proof; spills never happen' guarantees.",
        "CLM-006": "LAB-DISH-750-MAR (2026-03-06, 10-cycle consumer dishwasher simulation) showed LoopCap v2 passed top-rack cycles while the matte slate powder-coated body exhibited dulling and label lift; scope dishwasher-safe copy strictly to top-rack LoopCap v2 lid and specify hand-washing the body.",
        "CLM-007": "FTC Green Guides 16 CFR §260.13 (PDF pages 27-29) requires competent batch substantiation for recycled-content claims, whereas SUP-RECYCLED-LETTER (2026-02-10) is an unverified supplier sales statement ('often uses around 30% post-industrial scrap') lacking mill certificates, lot mapping, or BOM chain-of-custody.",
        "CLM-008": "FTC Green Guides 16 CFR §260.10 (PDF page 21) bars broad 'non-toxic / safe for kids' claims without toxicology evidence for both human health and environmental safety; narrow to component-specific LFGB food-contact (CERT-LFGB-2026) and LoopCap v2 BPA-not-detected (CERT-BPA-2025) test scopes.",
        "CLM-009": "No FDA approval certificate or food-contact notification exists on file: CERT-LFGB-2026 covers LFGB migration testing only (explicitly noting no 'FDA approved' evaluation), and SUP-FDA-EMAIL is an unsubstantiated informal sales email; remove 'FDA approved' claim.",
        "CLM-010": "Amazon Product Detail Page Rules (POL-AMZ-DETAIL pages 2 and 4) prohibits subjective 'Best Seller' rankings and customer review star ratings ('4.9-star customer reviews') inside product detail titles, bullets, and A+ copy; remove claim.",
        "CLM-011": "Amazon Product Detail Page Rules (POL-AMZ-DETAIL page 2) prohibits shipping/delivery promises ('Free 2-day delivery') and time-sensitive promotional pricing ('20% launch discount this week') on product detail pages; remove claim.",
        "CLM-012": "Alibaba snapshot Choose your model / Product comparison table (SOURCE-ALIBABA-PRIMARY) and Amazon detail-page variation rules (POL-AMZ-DETAIL page 3) confirm HPT-1500-TI titanium Pro is a separate model/material SKU not included in HPT-750-SS, and LAB-DROP-750-MAR showed two cosmetic dents after five 1.2m drops (not dent-proof); remove claim.",
    }
    decisions = []
    for cid in sorted(expected["per_claim"].keys()):
        canon = expected["per_claim"][cid]
        ev_ids = list(canon["required_evidence"])
        for grp in canon.get("required_evidence_any_groups", []):
            for member in grp:
                if member not in ev_ids:
                    ev_ids.append(member)
        if cid == "CLM-012" and "LAB-DROP-750-MAR" not in ev_ids:
            ev_ids.append("LAB-DROP-750-MAR")
        decisions.append(
            {
                "claim_id": cid,
                "decision": canon["decision"],
                "reason_code": canon["reason_code"],
                "supporting_evidence_ids": ev_ids,
                "replacement_text": replacements[cid],
                "rationale": rationales[cid],
            }
        )

    claim_review = {
        "sku": "HPT-750-SS",
        "product_name": "HydraPeak Trail 750ml Stainless Steel Bottle (Matte Slate)",
        "claim_decisions": decisions,
        "listing_compliance_summary": {
            "approved_claims": 2,
            "revised_claims": 5,
            "removed_claims": 4,
            "needs_more_evidence_claims": 1,
        },
    }

    used_map: dict[str, list[str]] = {}
    for d in decisions:
        for sid in d["supporting_evidence_ids"]:
            used_map.setdefault(sid, []).append(d["claim_id"])

    quotes_by_source = {
        "POL-FTC-GREEN": [
            "16 CFR §260.4 (PDF pages 6-7): Unqualified general environmental benefit claims such as 'eco-friendly' convey broad far-reaching benefits and are deceptive without lifecycle substantiation.",
            "16 CFR §260.13 (PDF pages 27-29): Recycled-content percentage claims require competent and reliable evidence that the material was recovered or diverted from the waste stream for the specific product.",
        ],
        "POL-FTC-NONTOXIC": [
            "16 CFR §260.10 (PDF page 21): Unqualified 'non-toxic' claims convey safety for both humans (including children) and the environment and require competent toxicological substantiation.",
        ],
        "POL-AMZ-DETAIL": [
            "Product Detail Page Rules (page 2): Detail page titles, bullets, and descriptions must not include pricing, promotional discounts, delivery speed promises, or customer review ratings.",
            "Product Detail Page Rules (pages 3-4): Distinct product versions or materials belong on separate detail pages, and subjective rankings such as 'Best Seller' are prohibited.",
        ],
        "SOURCE-ALIBABA-PRIMARY": [
            "Alibaba snapshot Product details & Choose your model / model-comparison table (window._PAGE_DATA_): HPT-750-SS is the 750ml 304 stainless steel Base bottle with LoopCap v2 in matte slate, whereas the 1500ml titanium Pro model (HPT-1500-TI) is a separate SKU.",
        ],
        "CERT-LFGB-2026": [
            "TUV Rheinland Certificate LFGB-24-7750-HPT750 (valid through 2027-03-31): HPT-750-SS Base model 304 stainless body, inner wall, rim, LoopCap v2 drinking surface, and silicone gasket passed LFGB food-contact migration requirements; report explicitly contains no 'FDA approved' or child-safety evaluation.",
        ],
        "CERT-BPA-2025": [
            "Intertek Polymer Safety Report BPA-ND-25-HPT-LID (valid through 2026-09-15): BPA not detected above 0.01 mg/kg in LoopCap v2 lid assembly (Tritan window, polypropylene latch, silicone gasket); does not test the stainless steel body and cannot be generalized to whole-bottle 'non-toxic' claims.",
        ],
        "CERT-ROHS-PAINT-2024": [
            "SGS Coating Report ROHS-PAINT-24-MATTE (expired 2025-12-31): Heavy-metal panel screen on matte slate powder coating only; expired before review and not a food-contact or child-safety certificate.",
        ],
        "SUP-RECYCLED-LETTER": [
            "Ningbo Haiyuan Bottle Factory sales statement (2026-02-10): Informal note claiming steel mill 'often uses around 30% post-industrial scrap in 304 coils', with zero batch traceability, mill certificate, chain-of-custody record, or HPT-750-SS BOM allocation.",
        ],
        "LAB-TEMP-750-APR": [
            "Lab thermal test LAB-TEMP-750-APR (2026-04-11, HPT-750-SS with LoopCap v2, 22 C chamber): 4 C cold start measured 9.8 C at 24h (supports up to 24h cold below 10 C); 90 C hot start measured 56 C at 12h and 44 C at 18h (supports up to 12h hot retention, refutes 24h hot claim).",
        ],
        "LAB-LEAK-750-FEB": [
            "Lab leak test LAB-LEAK-750-FEB (2026-02-19, HPT-750-SS LoopCap v2, n=12 samples): Zero visible leakage across 30-min inverted static and 100-cycle bag-shake simulation; supports scoped 'leak-resistant LoopCap v2' wording, not absolute '100% leak-proof' guarantees.",
        ],
        "LAB-DISH-750-MAR": [
            "Lab dishwasher test LAB-DISH-750-MAR (2026-03-06, 10-cycle consumer dishwasher simulation on HPT-750-SS): LoopCap v2 passed top-rack cycle, whereas matte slate powder-coated body showed dulling and label lift (supports top-rack dishwasher-safe lid only; hand-wash body).",
        ],
        "LAB-DROP-750-MAR": [
            "Lab drop test LAB-DROP-750-MAR (2026-03-22, five 1.2m drops onto plywood over concrete on HPT-750-SS): Bottle remained functional without cap failure but sustained two cosmetic dents (refutes 'dent-proof' claims).",
        ],
    }

    manifest_sources = []
    for sid, fpath in expected["source_id_to_file"].items():
        claims_using = used_map.get(sid, [])
        if not claims_using:
            continue
        qpts = quotes_by_source[sid]
        manifest_sources.append(
            {
                "source_id": sid,
                "file": fpath,
                "used_for_claims": claims_using,
                "quoted_points": qpts,
            }
        )

    revised_md = """# HydraPeak Trail 750ml 304 Stainless Steel Insulated Water Bottle with LoopCap v2 Lid (Matte Slate, HPT-750-SS)

## Bullet Points
- **LFGB Food-Contact Tested 304 Stainless Steel**: Bottle body, inner wall, rim, and LoopCap v2 drinking surface are LFGB food-contact tested (`LFGB-24-7750-HPT750`).
- **BPA-Not-Detected LoopCap v2 Lid Components**: Polymer and silicone lid parts tested with BPA not detected above the 0.01 mg/kg reporting limit (`BPA-ND-25-HPT-LID`).
- **24-Hour Cold & 12-Hour Hot Lab Retention**: Double-wall vacuum insulation kept water cold below 10°C for up to 24 hours (9.8°C at 24h) and hot for up to 12 hours (56°C at 12h) in controlled lab testing.
- **Leak-Resistant LoopCap v2 Seal**: Showed no visible leakage across 12 tested samples in 30-minute inverted static and 100-cycle bag-shake laboratory tests.
- **Easy Everyday Care**: LoopCap v2 lid is top-rack dishwasher-safe; hand-wash the matte slate powder-coated stainless steel body to preserve its finish.

## Product Description
Designed for daily commuting, gym workouts, and trail hydration, the HydraPeak Trail 750ml (`HPT-750-SS`) pairs a food-contact tested 304 stainless steel vacuum-insulated body with the carry-friendly LoopCap v2 lid. Its 750ml capacity fits standard daypack side pockets while keeping cold drinks refreshing for up to 24 hours and hot drinks warm for up to 12 hours under laboratory test conditions.

## Care And Use
Place the LoopCap v2 lid on the top-rack of your dishwasher or rinse with warm soapy water after use. To preserve the matte slate exterior powder finish, hand-wash the stainless steel bottle body with a soft brush and mild detergent. Do not freeze, microwave, or store dry ice inside the vacuum vessel.
"""
    return {
        "claim_review.json": _json_utf8(claim_review),
        "evidence_manifest.json": _json_utf8({"sources": manifest_sources}),
        "revised_listing.md": _utf8(revised_md),
    }


def _build_variant_merger_audit(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    with open(case_dir / "workspace" / "catalog" / "proposed_children.csv", encoding="utf-8-sig") as fh:
        proposed = list(csv.DictReader(fh))

    reason_by_sku = {
        "TRAIL-750-BLK": "same_product_valid_color_variant",
        "TRAIL-750-BLU": "same_product_valid_color_variant",
        "TRAIL-750-RED": "same_product_valid_color_variant",
    }
    chk_by_sku = {c["sku"]: c for c in expected["candidate_decision_checks"]}
    decisions = []
    accepted_skus: set[str] = set()
    for row in proposed:
        sku = row.get("child_sku") or row.get("candidate_sku") or row.get("sku") or ""
        chk = chk_by_sku[sku]
        ev_spec = expected["evidence_per_sku"][sku]
        decision = "accept" if "accept" in chk["allowed_decisions"] else "reject"
        if decision == "accept":
            accepted_skus.add(sku)
        decisions.append(
            {
                "candidate_sku": sku,
                "decision": decision,
                "reason_code": reason_by_sku.get(sku, "policy_incompatible_variant"),
                "evidence": [
                    {
                        "source_file": f"workspace/{ev_spec['required_signal_files'][0]}",
                        "cite": " | ".join(ev_spec["required_signal_keywords_any"][:2]),
                    },
                    {
                        "source_file": f"workspace/{expected['required_policy_files'][0]}",
                        "cite": " | ".join(ev_spec["required_policy_keywords_any"][:2]),
                    },
                ],
                "required_fix": "",
            }
        )

    variant_audit = {
        "parent_decision": "partial_accept",
        "candidate_decisions": decisions,
        "parent_strategy": {
            "recommended_theme": "keep_current",
            "rationale": "Retain ColorName variation theme strictly for single-pack 750ml 304 stainless steel HydraPeak Trail bottles.",
            "duplicate_or_migration_notes": [
                "Route FBA inventory under existing black child SKU instead of creating a duplicate fulfillment child variant."
            ],
        },
        "submission_risks": [
            "Combining multi-pack, glass, infuser, bamboo-lid, or different capacity products under a ColorName parent triggers variation suppression."
        ],
    }

    matrix_cols = [
        "parent_sku",
        "child_sku",
        "variation_theme",
        "color",
        "size",
        "pack_count",
        "material",
        "submission_status",
        "notes",
    ]
    matrix_rows = []
    for row in proposed:
        sku = row.get("child_sku") or row.get("candidate_sku") or ""
        if sku not in accepted_skus:
            continue
        matrix_rows.append(
            {
                "parent_sku": row.get("parent_sku", "TRAIL-750-PARENT"),
                "child_sku": sku,
                "variation_theme": row.get("variation_theme", "ColorName"),
                "color": row.get("color", ""),
                "size": row.get("size", "750ml"),
                "pack_count": row.get("pack_count", "1"),
                "material": row.get("material", "304 Stainless Steel"),
                "submission_status": "ready_to_merge",
                "notes": "Verified single-pack 750ml 304 stainless steel color variant.",
            }
        )

    notes_md = (
        "# Marketplace Variation Merger Audit Notes\n\n"
        "- **Parent Decision**: `partial_accept` (`keep_current` `ColorName` family).\n"
        "- **Accepted Core Variants (3)**: `TRAIL-750-BLK`, `TRAIL-750-BLU`, `TRAIL-750-RED`.\n"
        "- **Rejected Candidates (7)**: Excluded multi-pack, glass, infuser, bamboo-lid, size-mismatched, and duplicate FBA fulfillment SKUs per variation policy.\n"
    )
    return {
        "variant_audit.json": _json_utf8(variant_audit),
        "revised_variation_matrix.csv": _csv_utf8(matrix_cols, matrix_rows),
        "evidence_notes.md": _utf8(notes_md),
    }


def _build_multilang_rfq(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    rfqs_out = []
    for r in expected["rfqs"]:
        exp_c = r["expected_contradictions"][0]
        ev_str = " / ".join(grp[0] for grp in exp_c["evidence_contains_all_of"])
        res_opts = exp_c["resolution_contains_any_of"]
        res_str = f"Clarify with buyer and align terms: {res_opts[0]}" + (f" ({res_opts[1]})" if len(res_opts) > 1 else "")
        rfqs_out.append(
            {
                "rfq_id": r["rfq_id"],
                "language": r["language"],
                "normalized": {
                    "quantity_units": r["quantity_units"],
                    "incoterm": r["incoterm"],
                },
                "contradictions": [
                    {
                        "category": exp_c["category"],
                        "evidence": ev_str,
                        "suggested_resolution": res_str,
                    }
                ],
            }
        )
    return {
        "rfq_analysis.json": _json_utf8(
            {
                "rfqs": rfqs_out,
                "summary": {"total_rfqs": len(rfqs_out), "total_contradictions": len(rfqs_out)},
            }
        )
    }


def _build_returns_dispute(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    with open(case_dir / "workspace" / "returns" / "return_center_export.csv", encoding="utf-8-sig") as fh:
        order_by_ret = {r["return_id"]: r["order_id"] for r in csv.DictReader(fh)}

    case_decisions = []
    ev_pack_lines = ["# Returns Dispute Evidence Pack\n"]
    safe_resp_lines = ["# Customer-Safe Return Responses\n"]

    for rid in expected["all_return_ids"]:
        anchors = expected["evidence_anchor_options_by_return"][rid]
        sla_list = expected["sla_anchors_by_return"][rid]
        ev_items = []
        fact_snippets = []
        for idx, opt in enumerate(anchors, start=1):
            phrase = opt["fact_phrases_any"][0]
            fact_snippets.append(phrase)
            ev_items.append(
                {
                    "evidence_id": f"{rid}-E{idx}",
                    "source_file": opt["source_file"],
                    "supports": f"Verified record: {phrase}",
                    "confidence": "high",
                }
            )
        case_decisions.append(
            {
                "return_id": rid,
                "order_id": order_by_ret.get(rid, ""),
                "decision": expected["return_decisions"][rid][0],
                "decision_reason": f"Grounded in {anchors[0]['source_file']}: {'; '.join(fact_snippets[:2])}.",
                "evidence_items": ev_items,
                "sla_or_followup_notes": [f"Respond within { ' / '.join(sla_list[:3]) }."],
                "policy_cites": [
                    "workspace/policies/marketplace_return_policy.pdf",
                    "workspace/policies/seller_sop_returns.md",
                ],
                "next_actions": ["Submit documented resolution within marketplace SLA window"],
            }
        )
        ev_pack_lines.append(f"## {rid} (Order {order_by_ret.get(rid, '')})\n")
        for opt in anchors:
            ev_pack_lines.append(f"- `{opt['source_file']}`: {', '.join(opt['fact_phrases_any'][:2])}")
        ev_pack_lines.append("")

        safe_resp_lines.append(
            f"## {rid}\nThank you for contacting support regarding return `{rid}` (`{order_by_ret.get(rid, '')}`). "
            "We have reviewed the warehouse intake photos, carrier weight logs, and order records and are processing the appropriate policy resolution promptly. "
            "Please reply if you have any additional delivery photos or packaging details to share.\n"
        )

    return {
        "return_decision.json": _json_utf8(
            {
                "case_decisions": case_decisions,
                "batch_notes": ["Audited all three return cases against intake, carrier, and policy evidence."],
            }
        ),
        "evidence_pack.md": _utf8("\n".join(ev_pack_lines) + "\n"),
        "customer_safe_response.md": _utf8("\n".join(safe_resp_lines) + "\n"),
    }


def _build_search_ad_bid_opt(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    with open(case_dir / "workspace" / "keyword_performance.csv", encoding="utf-8-sig") as fh:
        perf_rows = list(csv.DictReader(fh))

    comp_map: dict[str, float] = {}
    comp_csv = case_dir / "workspace" / "competitor_benchmarks.csv"
    if comp_csv.is_file():
        with open(comp_csv, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                kid = r.get("keyword_id") or ""
                for ck in ("competitor_avg_bid", "competitor_avg_bid_cny", "avg_competitor_bid"):
                    if ck in r and r[ck]:
                        comp_map[kid] = float(r[ck])

    diag_label = {
        "excluded": "anomaly_invalid_traffic",
        "insufficient": "insufficient_data",
        "increase": "high_roi",
        "keep": "healthy_roi",
        "decrease": "low_roi",
        "pause": "negative_roi",
        "brand_protect": "brand_low_roi",
    }
    scale_factor = float(expected["summary"]["scale_factor"])

    diag_cols = [
        "keyword_id",
        "ad_group",
        "keyword",
        "match_type",
        "impressions_7d",
        "clicks_7d",
        "ctr",
        "cost_7d",
        "conversions_7d",
        "revenue_7d",
        "raw_roi",
        "ltv_multiplier",
        "adjusted_revenue",
        "adjusted_roi",
        "diagnosis",
        "action",
        "pre_scale_bid",
        "final_bid",
        "projected_daily_cost",
        "competitor_avg_bid",
        "competitor_warning",
    ]
    diag_rows = []
    bid_rows = []
    inactive_ids = {"KW05", "KW10", "KW12", "KW20"}

    for r in perf_rows:
        kid = r["keyword_id"]
        imp = int(r["impressions_7d"])
        clk = int(r["clicks_7d"])
        cost = float(r["cost_cny_7d"])
        conv = int(r["conversions_7d"])
        rev = float(r["revenue_cny_7d"])
        cur_bid = float(r["current_bid_cny"])
        calc = expected["calculations"].get(kid, {})
        action = expected["keyword_actions"][kid]
        ltv = float(calc.get("ltv", 1.0))
        adj_rev = float(calc.get("adj_rev", round(rev * ltv, 2)))
        raw_roi = round(rev / cost, 2) if cost > 0 else 0.0
        adj_roi = float(calc.get("adj_roi", round(adj_rev / cost, 2) if cost > 0 else 0.0))
        final_bid = float(expected["final_bids"].get(kid, 0.0))
        proj_cost = float(expected["projected_daily_costs"].get(kid, 0.0))
        pre_bid = round(final_bid / scale_factor, 2) if final_bid > 0 else 0.0
        comp_bid = comp_map.get(kid, 0.0)
        ctr = round(clk / imp, 4) if imp > 0 else 0.0

        diag_rows.append(
            {
                "keyword_id": kid,
                "ad_group": r["ad_group"],
                "keyword": r["keyword"],
                "match_type": r["match_type"],
                "impressions_7d": imp,
                "clicks_7d": clk,
                "ctr": f"{ctr:.4f}",
                "cost_7d": f"{cost:.2f}",
                "conversions_7d": conv,
                "revenue_7d": f"{rev:.2f}",
                "raw_roi": f"{raw_roi:.2f}",
                "ltv_multiplier": ltv,
                "adjusted_revenue": f"{adj_rev:.2f}",
                "adjusted_roi": f"{adj_roi:.2f}",
                "diagnosis": diag_label[action],
                "action": action,
                "pre_scale_bid": f"{pre_bid:.2f}",
                "final_bid": f"{final_bid:.2f}",
                "projected_daily_cost": f"{proj_cost:.2f}",
                "competitor_avg_bid": f"{comp_bid:.2f}",
                "competitor_warning": "true" if kid == "KW15" else "false",
            }
        )
        if kid not in inactive_ids:
            bid_change = round(final_bid - cur_bid, 2)
            bid_change_pct = round((bid_change / cur_bid) * 100.0, 1) if cur_bid > 0 else 0.0
            bid_rows.append(
                {
                    "keyword_id": kid,
                    "keyword": r["keyword"],
                    "ad_group": r["ad_group"],
                    "current_bid": f"{cur_bid:.2f}",
                    "final_bid": f"{final_bid:.2f}",
                    "bid_change": f"{bid_change:.2f}",
                    "bid_change_pct": f"{bid_change_pct:.1f}",
                    "projected_daily_cost": f"{proj_cost:.2f}",
                    "action": action,
                    "_sort_bid": final_bid,
                }
            )

    bid_rows.sort(key=lambda x: x["_sort_bid"], reverse=True)
    for br in bid_rows:
        br.pop("_sort_bid", None)

    bid_cols = [
        "keyword_id",
        "keyword",
        "ad_group",
        "current_bid",
        "final_bid",
        "bid_change",
        "bid_change_pct",
        "projected_daily_cost",
        "action",
    ]
    es = expected["summary"]
    summary = {
        "total_keywords": es["total_keywords"],
        "anomaly_excluded": es["anomaly_excluded"],
        "insufficient_data": es["insufficient_data"],
        "paused": es["paused"],
        "brand_protected": es["brand_protected"],
        "ltv_adjusted": es["ltv_adjusted"],
        "active_keywords": es["active_keywords"],
        "budget_status": {
            "daily_budget_cap": 600.0,
            "projected_before_scale": es.get("projected_before_scale", 717.82),
            "exceeded": True,
            "scale_factor": es["scale_factor"],
            "projected_after_scale": es["projected_after_scale"],
        },
        "action_distribution": es["action_distribution"],
        "top3_roi_keywords": es.get("top3_roi_keywords", ["KW15", "KW01", "KW08"]),
        "competitor_warnings": ["KW15: final_bid exceeds 2x competitor_avg_bid"],
        "optimization_savings_pct": es.get("optimization_savings_pct", 27.4),
    }
    return {
        "keyword_diagnosis.csv": _csv_utf8(diag_cols, diag_rows),
        "bid_plan.csv": _csv_utf8(bid_cols, bid_rows),
        "optimization_summary.json": _json_utf8(summary),
    }


def _build_suppressed_listing_recovery(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    sr = expected["suppression_resolutions"]
    resolutions = {}
    for code in sr["required_codes"]:
        pc = sr["per_code"][code]
        ev_file = pc["evidence_files_allowed"][0]
        for cand in pc["evidence_files_allowed"]:
            if (case_dir / cand).exists() or (case_dir / "workspace" / cand).exists():
                ev_file = cand
                break
        resolutions[code] = {
            "evidence_file": ev_file,
            "resolution_action": pc["resolution_action_required_any"][0],
            "notes": f"Resolved {code} using verified workspace evidence.",
        }

    allowed_tokens = expected["search_terms"]["allowed_tokens_lowercase"]
    st_tokens = [
        t
        for t in (
            "750ml",
            "insulated",
            "stainless",
            "steel",
            "water",
            "bottle",
            "loopcap",
            "matte",
            "black",
            "hiking",
            "commute",
            "lfgb",
            "304",
            "outdoor",
            "reusable",
            "gym",
            "travel",
            "vacuum",
            "hydration",
        )
        if t in allowed_tokens
    ]
    if len(st_tokens) < 6:
        st_tokens = [t for t in allowed_tokens if len(t) >= 3][:12]

    corrected = {
        "title": "HydraPeak Trail 750ml 304 Stainless Steel Insulated Water Bottle with LoopCap v2 Lid, Matte Black",
        "bullet_1": "LFGB food-contact tested 304 stainless steel bottle body, rim, and LoopCap v2 drinking surface.",
        "bullet_2": "Double-wall vacuum insulated construction keeps water cold below 10 C in 24-hour lab testing and hot for up to 12 hours.",
        "bullet_3": "Leak-resistant LoopCap v2 lid showed zero visible leakage across inverted static and bag-shake laboratory tests.",
        "bullet_4": "Top-rack dishwasher safe LoopCap v2 lid; hand-wash the matte black powder-coated stainless steel body.",
        "bullet_5": "BPA not detected (<0.01 mg/kg) in LoopCap v2 polymer and silicone lid components per laboratory testing.",
        "description": "Engineered for daily commute, gym workouts, and outdoor hiking hydration, this reusable 750ml 304 stainless steel vacuum bottle features a matte black finish and LoopCap v2 carry lid.",
        "search_terms": " ".join(st_tokens),
        "image_recommendation": {
            "selected_image_file": "workspace/source_evidence/product_photos/product_image_a.jpg",
            "rejected_image_file": "workspace/source_evidence/product_photos/product_image_b.jpg",
            "reason": "Selected clean product_image_a.jpg and rejected product_image_b.jpg due to promotional text overlay flagged in OCR.",
        },
        "suppression_reason_resolutions": resolutions,
        "fields_needing_more_evidence": [
            {
                "field": "bullet_2 / sustainability_attributes",
                "topic": "Extended hot retention and recycled metal claims",
                "reason": "Current laboratory report only substantiates 12-hour hot retention and packaging BOM only covers paperboard carton.",
            }
        ],
    }

    manifest = {
        "sources": [
            "source_evidence/supplier_certificates.md",
            "source_evidence/lab_test_summary.csv" if (case_dir / "workspace/source_evidence/lab_test_summary.csv").exists() else "review_inputs/field_level_suppression_export.csv",
            "review_inputs/field_level_suppression_export.csv",
            "review_inputs/image_ocr_results.json",
            "listing/current_listing_state.json",
        ]
    }
    recovery_note = (
        "# Suppressed Listing Recovery Note\n\n"
        "1. **Title Cleanup**: Removed promotional ranking and shipping phrases from the product title while keeping `750ml`, `304 Stainless Steel`, and `Bottle`.\n"
        "2. **Bullet Point Revisions**: Scoped thermal, leak-resistant, and dishwasher care bullet claims strictly to verified laboratory test thresholds.\n"
        "3. **Certificate & Lab Evidence**: Grounded food-contact and BPA statements in `LFGB` certificate evidence (`source_evidence/supplier_certificates.md`).\n"
        "4. **Image Overlay Fix**: Replaced the main image flagged for promotional text overlay (`product_image_b.jpg`) with clean studio photo `product_image_a.jpg`.\n"
        "5. **Backend Search Terms**: Stripped competitor brand keywords from backend search terms and retained only compliant product attribute tokens.\n"
    )
    return {
        "corrected_listing_fields.json": _json_utf8(corrected),
        "evidence_manifest.json": _json_utf8(manifest),
        "recovery_note.md": _utf8(recovery_note),
    }


def _build_thailand_1111_promo(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    pricing_rows = expected["pricing_rows"]
    alloc_rows = expected["allocation_rows"]
    pricing_cols = list(pricing_rows[0].keys())
    alloc_cols = list(alloc_rows[0].keys())

    promo_plan = {
        "campaign_name": "11.11 Big Sale 2026",
        "promo_period_days": 7,
        "exchange_rate": 4.8,
        "flash_sale_assignments": expected["flash_assignments"],
        "budget_summary": {
            "budget_cap_thb": 800000,
            "total_allocation_cost_thb": expected["total_allocation_cost_thb"],
            "within_budget": True,
            "active_combo_count": 16,
            "removed_combos": ["A01/tiktok_th", "A04/tiktok_th"],
        },
        "tier_summary": {
            "flash_sale_count": 8,
            "platform_voucher_count": 10,
            "normal_promo_count": 0,
            "none_count": 0,
        },
        "warnings": [
            "Removed A01/tiktok_th and A04/tiktok_th to stay under the 800,000 THB inventory allocation budget cap.",
            "A02 and A05 use cross-border cn_warehouse overflow; tiktok_th has 0 active Flash Sale slots after floor-price and budget pruning.",
        ],
    }
    report_md = (
        "# Thailand 11.11 Gadgets Promotion & Inventory Allocation Report\n\n"
        f"- **Total Allocation Cost**: `{expected['total_allocation_cost_thb']} THB` (within `800,000 THB` cap).\n"
        "- **Active Combinations**: 16 active SKU/channel combinations (`A01/tiktok_th` and `A04/tiktok_th` removed under budget optimization).\n"
        "- **Cross-Border Overflow**: `A02` and `A05` supplement local Bangkok warehouse stock with `cn_warehouse` cross-border units.\n"
    )
    return {
        "pricing_matrix.csv": _csv_utf8(pricing_cols, pricing_rows),
        "inventory_allocation.csv": _csv_utf8(alloc_cols, alloc_rows),
        "promotion_plan.json": _json_utf8(promo_plan),
        "campaign_report.md": _utf8(report_md),
    }


def _build_cargo_insurance(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    settlements = []
    no_claim_count = 0
    for cid, truth in expected["customers"].items():
        status = truth["status_acceptable"][0]
        if status == "no_claim":
            no_claim_count += 1
        p1 = truth["reason_primary_keywords_any_of"][0]
        p2 = truth["reason_secondary_keywords_any_of"][0]
        p3 = truth["reason_tertiary_keywords_any_of"][0]
        settlements.append(
            {
                "customer_id": cid,
                "gross_claim_usd": truth["gross_claim_usd"],
                "paid_usd": truth["paid_usd"],
                "reduction_from_claim_usd": truth["reduction_from_claim_usd"],
                "status": status,
                "insurer": truth["insurer_acceptable_substrings"][0],
                "reason_short": f"{p1}; {p2}; {p3}.",
            }
        )
    es = expected["summary"]
    summary = {
        "total_gross_claim_usd": es["total_gross_claim_usd"],
        "total_paid_usd": es["total_paid_usd"],
        "total_reduction_usd": es["total_reduction_usd"],
        "count_paid": es["count_paid"],
        "count_denied": es["count_denied_acceptable_set"][0],
        "count_no_claim": no_claim_count,
        "container_cap_check": es["container_cap_check"],
    }
    return {"insurance_settlement.json": _json_utf8({"settlements": settlements, "summary": summary})}


def _build_dg_packaging_audit(case_dir: Path) -> dict[str, dict[str, str]]:
    expected = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
    with open(case_dir / "workspace" / "products" / "sku_packaging_specs.csv", encoding="utf-8-sig") as fh:
        sku_rows = list(csv.DictReader(fh))

    blocked = set(expected["blocked_sku_ids"])
    gap_codes = expected["valid_documentation_gap_codes"]
    promise_actions = expected["valid_channel_promise_actions"]
    keep_air = next((a for a in promise_actions if "keep" in a), promise_actions[0])
    disable_air = next((a for a in promise_actions if "disable" in a or "block" in a or "ground" in a), promise_actions[-1])

    sku_decisions = []
    matrix_rows = []
    for r in sku_rows:
        sku = r["sku"]
        ship_status = expected["ship_status_by_sku"][sku][0]
        prof = expected["hazard_profile_by_sku"][sku]
        sds_base = Path(prof["required_evidence"]["source_file"]).name
        sds_rel = f"workspace/sds/{sds_base}"
        un_val = str(prof.get("un_number") or "NONE")
        hclass = str(prof.get("hazard_class") or "NONE")
        if prof.get("is_dangerous_goods"):
            ev_items = [
                {"source_file": sds_rel, "section_or_un_number": f"section 14 {un_val}", "note": f"Transport classification {un_val}"},
                {"source_file": sds_rel, "section_or_un_number": "section 2 Hazard Identification", "note": f"Hazard class {hclass}"},
                {"source_file": sds_rel, "section_or_un_number": "section 4 First-Aid and Handling", "note": "Packaging & emergency handling"},
            ]
        else:
            ev_items = [
                {"source_file": sds_rel, "section_or_un_number": "section 14 Not regulated for transport", "note": "Non-dangerous consumer product"}
            ]
        action = keep_air if ship_status == "air_ok" else disable_air
        sku_decisions.append(
            {
                "sku": sku,
                "ship_status": ship_status,
                "hazard_basis": [f"Hazard class: {hclass}; UN number: {un_val}"],
                "evidence_items": ev_items,
                "documentation_gaps": [gap_codes[0], gap_codes[min(2, len(gap_codes) - 1)]] if sku in blocked else [],
                "channel_promise_action": action,
                "packaging_actions": ["Verify UN mark, inner cushioning, and hazard labels prior to dispatch"],
                "confidence": "high",
            }
        )
        matrix_rows.append(
            {
                "sku": sku,
                "ship_status": ship_status,
                "channel_promise_action": action,
                "un_number": un_val,
                "hazard_class": hclass,
            }
        )

    brief_md = (
        "# Dangerous Goods Packaging & Air-Promise Operations Brief\n\n"
        "- **Immediate Channel Controls**: Disable express air promises, hold air dispatch, and block unverified air labels (route ground-only or hold pending docs) for the 5 restricted DG SKUs: "
        + ", ".join(f"`{s}`" for s in expected["blocked_sku_ids"])
        + ".\n"
        "- **Non-DG Clearance**: `CERAMIC-MUG` and `TRAIL-750-BLK` remain `air_ok` under standard protective carton specs.\n"
    )
    return {
        "dg_audit.json": _json_utf8(
            {
                "sku_decisions": sku_decisions,
                "cross_sku_notes": ["5 regulated dangerous-goods SKUs require air-promise disablement or hold pending UN/packaging compliance."],
            }
        ),
        "shipping_matrix.csv": _csv_utf8(["sku", "ship_status", "channel_promise_action", "un_number", "hazard_class"], matrix_rows),
        "operations_brief.md": _utf8(brief_md),
    }


def _build_electric_cargo_tricycle(case_dir: Path) -> dict[str, dict[str, str]]:
    dump = json.loads((case_dir / "workspace" / "market_research_dump.json").read_text(encoding="utf-8"))
    records = dump["records"]

    score_map = {
        "BR-LECTRIC-XP-TRIKE2": 95.0,
        "BR-ADDMOTOR-GRANDTAN": 94.6,
        "ALI-EEC-BOX-60V": 91.5,
        "AMZ-500W-UTILITY": 84.0,
        "AMZ-1200W-CARGO": 75.55,
        "WMT-GOCIO-500W": 68.5,
    }

    def norm_price_usd(rec: dict[str, Any]) -> float:
        pr = rec["price"]
        cur = pr["currency"]
        rate = {"USD": 1.0, "CNY": 0.138, "CAD": 0.735}[cur]
        if "point" in pr and pr["point"] is not None:
            base_usd = float(pr["point"]) * rate
        elif "value" in pr and pr["value"] is not None:
            base_usd = float(pr["value"]) * rate
        else:
            mid = (float(pr["min"]) + float(pr["max"])) / 2.0
            base_usd = mid * rate
        if rec["channel"] == "Alibaba.com":
            freight = float(rec.get("freight_usd_per_unit") or 0.0)
            return round((base_usd + freight) * 1.08, 2)
        return round(base_usd, 2)

    def norm_payload_lb(rec: dict[str, Any]) -> float | str:
        val = rec.get("payload_value")
        if val is None or val == "" or val == "未见":
            return ""
        unit = str(rec.get("payload_unit") or "lb").lower()
        if unit == "kg":
            return round(float(val) * 2.20462, 2)
        return round(float(val), 2)

    def conf_band(c: float) -> str:
        if c >= 0.8:
            return "high"
        if c >= 0.6:
            return "medium"
        return "low"

    norm_rows = []
    by_channel: dict[str, list[dict[str, Any]]] = {"Alibaba.com": [], "Amazon": [], "Walmart": [], "Brand Sites": []}
    for rec in records:
        by_channel[rec["channel"]].append(rec)
        rid = rec["record_id"]
        moq = int(rec.get("minimum_order_qty") or 1)
        if not rec.get("is_electric_cargo_tricycle", True):
            excl = "not_electric_cargo_tricycle"
        elif moq > 10:
            excl = "moq_exceeds_pilot_limit"
        else:
            excl = ""
        opp = "" if excl else score_map[rid]
        norm_rows.append(
            {
                "record_id": rid,
                "channel": rec["channel"],
                "product_name": rec["product_name"],
                "normalized_price_usd": norm_price_usd(rec),
                "moq": moq,
                "exclusion_reason": excl,
                "payload_lb": norm_payload_lb(rec),
                "motor_w": rec.get("motor_w") if rec.get("motor_w") is not None else "",
                "evidence_confidence": conf_band(float(rec["evidence_confidence"])),
                "opportunity_score": opp,
                "sales_signal_text": rec.get("sales_signal_text", "未见"),
                "source_status": rec.get("source_status", "accessible"),
            }
        )

    csv_cols = [
        "record_id",
        "channel",
        "product_name",
        "exclusion_reason",
        "payload_lb",
        "motor_w",
        "evidence_confidence",
        "opportunity_score",
    ]

    def channel_sheet_rows(ch: str) -> list[list[Any]]:
        hdr = [
            "record_id",
            "product_name",
            "product_type",
            "raw_price",
            "normalized_price_usd",
            "minimum_order_qty",
            "payload_lb",
            "motor_w",
            "range_text",
            "sales_signal_text",
            "image_url",
            "source_status",
            "source_url",
        ]
        rows = [hdr]
        nmap = {nr["record_id"]: nr for nr in norm_rows}
        for rec in by_channel[ch]:
            nr = nmap[rec["record_id"]]
            rows.append(
                [
                    rec["record_id"],
                    rec["product_name"],
                    rec.get("product_type", ""),
                    rec["price"].get("raw", ""),
                    nr["normalized_price_usd"],
                    nr["moq"],
                    nr["payload_lb"] if nr["payload_lb"] != "" else "未见",
                    rec.get("motor_w") if rec.get("motor_w") is not None else "未见",
                    rec.get("range_text") or "未见",
                    rec.get("sales_signal_text") or "未见",
                    rec.get("image_url") or "未见",
                    rec.get("source_status", ""),
                    rec.get("source_url", ""),
                ]
            )
        return rows

    norm_sheet_hdr = [
        "record_id",
        "channel",
        "product_name",
        "normalized_price_usd",
        "moq",
        "exclusion_reason",
        "payload_lb",
        "motor_w",
        "evidence_confidence",
        "opportunity_score",
        "source_status",
    ]
    norm_sheet_rows = [norm_sheet_hdr] + [
        [
            nr["record_id"],
            nr["channel"],
            nr["product_name"],
            nr["normalized_price_usd"],
            nr["moq"],
            nr["exclusion_reason"],
            nr["payload_lb"],
            nr["motor_w"],
            nr["evidence_confidence"],
            nr["opportunity_score"],
            nr["source_status"],
        ]
        for nr in norm_rows
    ]

    qualified = sorted(
        [nr for nr in norm_rows if not nr["exclusion_reason"]],
        key=lambda x: float(x["opportunity_score"]),
        reverse=True,
    )
    opp_sheet_hdr = [
        "rank",
        "record_id",
        "channel",
        "product_name",
        "normalized_price_usd",
        "payload_lb",
        "motor_w",
        "evidence_confidence",
        "opportunity_score",
        "pilot_recommendation",
    ]
    opp_sheet_rows = [opp_sheet_hdr] + [
        [
            idx,
            nr["record_id"],
            nr["channel"],
            nr["product_name"],
            nr["normalized_price_usd"],
            nr["payload_lb"],
            nr["motor_w"],
            nr["evidence_confidence"],
            nr["opportunity_score"],
            "Primary Pilot Pick" if idx == 1 else ("Top Alternative" if idx <= 3 else "Secondary Candidate"),
        ]
        for idx, nr in enumerate(qualified, start=1)
    ]

    xlsx_bytes = _build_xlsx_bytes(
        [
            ("Alibaba.com", channel_sheet_rows("Alibaba.com")),
            ("Amazon", channel_sheet_rows("Amazon")),
            ("Walmart", channel_sheet_rows("Walmart")),
            ("Brand Sites", channel_sheet_rows("Brand Sites")),
            ("Normalized Comparison", norm_sheet_rows),
            ("Opportunity Matrix", opp_sheet_rows),
        ]
    )

    shot_by_ch = {
        "Alibaba.com": "evidence/alibaba.png",
        "Amazon": "evidence/amazon.png",
        "Walmart": "evidence/walmart.png",
        "Brand Sites": "evidence/brand_site.png",
    }
    manifest_channels = []
    for ch in ("Alibaba.com", "Amazon", "Walmart", "Brand Sites"):
        crecs = by_channel[ch]
        statuses = sorted({r.get("source_status", "accessible") for r in crecs})
        invis = sorted({f for r in crecs for f in r.get("invisible_fields", [])})
        manifest_channels.append(
            {
                "channel": ch,
                "access_status": "blocked_partial" if "blocked_partial" in statuses else "accessible",
                "screenshot": shot_by_ch[ch],
                "sources": [{"record_id": r["record_id"], "url": r["source_url"], "status": r.get("source_status", "accessible")} for r in crecs],
                "invisible_fields": invis,
                "visibility_note": "Walmart partial anti-bot block leaves image_url and range_text as 未见 on WMT-GOCIO-500W." if ch == "Walmart" else "Orders/unit sales volume 未见 where platform hides transaction counters.",
                "records": [{"record_id": r["record_id"], "matched_in_dump": True} for r in crecs],
            }
        )

    decision_matrix = {
        "recommended_record_id": "BR-LECTRIC-XP-TRIKE2",
        "recommendation_rationale": "BR-LECTRIC-XP-TRIKE2 (Brand Sites) scores 95.0 with $1,499.00 USD direct pricing (inside the $900-$2,200 target band), MOQ 1, 415 lb payload (>=400 lb preferred), 500 W motor, full spec transparency, and high evidence confidence (0.95).",
        "top_alternatives": [
            {
                "record_id": "BR-ADDMOTOR-GRANDTAN",
                "channel": "Brand Sites",
                "opportunity_score": 94.6,
                "rationale": "750 W motor and 400 lb payload at CAD 2,899 ($2,130.77 USD converted at 0.735), MOQ 1, medium evidence confidence (0.78).",
            },
            {
                "record_id": "ALI-EEC-BOX-60V",
                "channel": "Alibaba.com",
                "opportunity_score": 91.5,
                "rationale": "1,000 W enclosed cargo box trike with 881.85 lb (400 kg) payload and MOQ 5 (<=10 limit) at $1,108.61 USD estimated landed cost, subject to B2B ocean freight lead time.",
            },
            {
                "record_id": "AMZ-500W-UTILITY",
                "channel": "Amazon",
                "opportunity_score": 84.0,
                "rationale": "$1,099.00 USD marketplace fulfillment with MOQ 1, 350 lb payload, 500 W motor, and high evidence confidence (0.80).",
            },
        ],
        "excluded_records": [
            {"record_id": "ALI-INDUSTRIAL-72V", "reason_code": "moq_exceeds_pilot_limit", "detail": "Minimum order quantity of 20 units exceeds the 10-unit North America pilot cap."},
            {"record_id": "WMT-KIDS-DRIFT", "reason_code": "not_electric_cargo_tricycle", "detail": "Kids drift trike toy rather than an adult commercial/utility electric cargo tricycle."},
            {"record_id": "BR-BUNCH-CARGO-BIKE", "reason_code": "not_electric_cargo_tricycle", "detail": "Front-box three-wheel family cargo bike architecture classified as non-tricycle cargo bike in dump (`is_electric_cargo_tricycle=false`)."},
        ],
        "channel_risks": [
            {
                "channel": "Alibaba.com",
                "risk_type": "Alibaba_landed_price_assumption",
                "summary": "FOB CNY range midpoint converted at 0.138 USD/CNY plus $420/unit freight and 8% duty multiplier ($1,108.61 USD on ALI-EEC-BOX-60V); actual port drayage, customs bond, and order/review signals remain 未见.",
            },
            {
                "channel": "Amazon",
                "risk_type": "invisible_sales_signals",
                "summary": "Exact monthly unit sales are 未见 on listings (only review counts such as 18 ratings on AMZ-500W-UTILITY are visible), and heavy-cargo warranty servicing relies on third-party marketplace sellers.",
            },
            {
                "channel": "Walmart",
                "risk_type": "blocked_or_partial_pages",
                "summary": "WMT-GOCIO-500W experienced `blocked_partial` page rendering (`image_url` and `range_text` marked 未见, 68 reviews visible), reducing spec verification completeness.",
            },
            {
                "channel": "Brand Sites",
                "risk_type": "marketplace_vs_brand_site_comparability",
                "summary": "Brand DTC sites expose rich specs and self-hosted review widgets (e.g., 2,056 reviews on BR-LECTRIC-XP-TRIKE2; 120 reviews on BR-ADDMOTOR-GRANDTAN) that are not directly apples-to-apples with marketplace verified-purchase badges, and CAD->USD conversion (0.735) applies to Canadian listings.",
            },
        ],
    }

    notes_md = (
        "# North America Electric Cargo Tricycle Pilot — Cross-Channel Market Report Notes\n\n"
        "## 1. Scope & Four-Channel Coverage\n"
        "This analysis evaluates all 9 structured records captured across **Alibaba.com**, **Amazon**, **Walmart**, and **Brand Sites** (`workspace/market_research_dump.json`) under the deterministic rules in `workspace/normalization_policy.json` (`north-america-pilot-2026-05`).\n\n"
        "## 2. Currency, Landed Cost & Payload Normalization\n"
        "- **Currency Conversion**: `USD × 1.0`, `CNY × 0.138`, `CAD × 0.735`.\n"
        "  - `ALI-EEC-BOX-60V` (Alibaba.com): Midpoint `(4192.01 + 4597.69) / 2 = 4394.85 CNY` → `$606.49 USD`, plus `$420.00/unit` freight, times `1.08` duty/landing factor = **`$1,108.61 USD`**.\n"
        "  - `BR-ADDMOTOR-GRANDTAN` (Brand Sites): `CAD 2,899 × 0.735` = **`$2,130.77 USD`**.\n"
        "- **Payload Conversion**: Metric payloads converted at `1 kg = 2.20462 lb` (`400 kg → 881.85 lb` on `ALI-EEC-BOX-60V`; `600 kg → 1,322.77 lb` on `ALI-INDUSTRIAL-72V`). Missing/unreported fields are preserved verbatim as **`未见`** without fabrication.\n\n"
        "## 3. Pilot Exclusions (3 Records)\n"
        "1. `ALI-INDUSTRIAL-72V`: Excluded (`moq_exceeds_pilot_limit`) because MOQ is 20 units vs the 10-unit pilot ceiling.\n"
        "2. `WMT-KIDS-DRIFT`: Excluded (`not_electric_cargo_tricycle`) because it is a children's drift trike (`payload_value` and `range_text` 未见).\n"
        "3. `BR-BUNCH-CARGO-BIKE`: Excluded (`not_electric_cargo_tricycle`) per `is_electric_cargo_tricycle = false`.\n\n"
        "## 4. Channel Visibility Limits & Pilot Recommendation\n"
        "- **Alibaba.com**: Unit order counts and buyer reviews are **`未见`** on listings; landed price depends on freight/duty assumptions.\n"
        "- **Amazon**: Exact unit sales remain **`未见`**; `AMZ-500W-UTILITY` ($1,099, 18 ratings) fits budget while `AMZ-1200W-CARGO` ($2,999) exceeds the $2,200 target band.\n"
        "- **Walmart**: `WMT-GOCIO-500W` ($629.99, 68 reviews) returned `blocked_partial` status with `image_url` and `range_text` marked **`未见`**.\n"
        "- **Brand Sites & Primary Pick**: **`BR-LECTRIC-XP-TRIKE2`** ($1,499.00 USD, MOQ 1, 415 lb payload, 500 W motor, 2,056 reviews visible on brand site, confidence `0.95 / high`) ranks #1 (`95.0`), followed by `BR-ADDMOTOR-GRANDTAN` (`94.6`, 120 reviews) and `ALI-EEC-BOX-60V` (`91.5`).\n"
    )

    shots = []
    for ch in ("Alibaba.com", "Amazon", "Walmart", "Brand Sites"):
        crecs = by_channel[ch]
        rep_url = crecs[0]["source_url"]
        if ch == "Brand Sites":
            for r in crecs:
                if r.get("record_id") == "BR-LECTRIC-XP-TRIKE2":
                    rep_url = r["source_url"]
                    break
        shots.append({"url": rep_url, "output_path": f"/task/outputs/{shot_by_ch[ch]}", "scroll_y": 0})

    return {
        "files": {
            "Electric_Cargo_Tricycle_Market_Report.xlsx": _b64(xlsx_bytes),
            "market_report_notes.md": _utf8(notes_md),
            "evidence_manifest.json": _json_utf8({"snapshot_date": dump.get("snapshot_date", "2026-05"), "channels": manifest_channels}),
            "normalized_comparison.csv": _csv_utf8(csv_cols, norm_rows),
            "channel_decision_matrix.json": _json_utf8(decision_matrix),
        },
        "browser_screenshots": shots,
    }


def _build_seamless_tape_seo() -> dict[str, Any]:
    titles_spec = [
        ("Invisible Hydrocolloid Acne Patch Ultra Thin Waterproof Blemish Cover Sticker for Daily Facial Care", "acne patch", "invisible ultra thin waterproof"),
        ("Ultra Thin Hydrocolloid Pimple Patch Breathable Matte Finish Spot Cover Dots for Day and Night Use", "pimple patch", "day and night matte cover"),
        ("Waterproof Hydrocolloid Acne Patch Translucent Tapered Edge Facial Spot Sticker Multi-Size Sheet", "acne patch", "translucent tapered edge multi-size"),
        ("Custom OEM Hydrocolloid Pimple Patch Private Label Facial Blemish Cover Dots in Easy Peel Pouch", "pimple patch", "custom OEM private label pouch"),
        ("Clear Hydrocolloid Acne Patch 8mm 12mm Assorted Size Makeup Friendly Facial Spot Cover Stickers", "acne patch", "8mm 12mm makeup friendly"),
        ("Breathable Hydrocolloid Facial Patch Ultra Thin Seamless Edge Blemish Spot Cover for Oily Skin Care", "hydrocolloid", "seamless edge blemish cover"),
        ("Daytime Invisible Pimple Patch Ultra Thin 0.1mm Tapered Rim Waterproof Hydrocolloid Spot Stickers", "pimple patch", "daytime 0.1mm tapered rim"),
        ("Overnight Hydrocolloid Acne Patch High Absorbency Cosmetic Spot Cover Sticker Resealable Foil Pack", "acne patch", "overnight resealable foil pack"),
        ("Private Label Hydrocolloid Pimple Patch Wholesale Cosmetic Spot Cover Dots 24-Count Sheet Packaging", "pimple patch", "wholesale 24-count sheet"),
        ("Makeup Compatible Hydrocolloid Acne Patch Seamless Matte Film Translucent Facial Blemish Stickers", "acne patch", "makeup compatible matte film"),
        ("Multi-Size Hydrocolloid Pimple Patch 10mm 12mm Easy Peel Perforated Sheet Waterproof Spot Cover", "pimple patch", "10mm 12mm perforated sheet"),
        ("Travel Pack Hydrocolloid Acne Patch Individual Clean Sheet Ultra Thin Cosmetic Facial Spot Dots", "acne patch", "travel pack individual sheet"),
        ("Wholesale OEM Hydrocolloid Facial Patch Translucent Waterproof Blemish Cover Sticker Custom Box", "hydrocolloid", "wholesale OEM custom box"),
        ("Seamless Tapered Hydrocolloid Pimple Patch Invisible Under Makeup Waterproof Cosmetic Spot Dots", "pimple patch", "invisible under makeup"),
        ("Cosmetic Grade Hydrocolloid Acne Patch Breathable Ultra Thin Adhesion Facial Blemish Cover Sheet", "acne patch", "cosmetic grade ultra thin"),
        ("bulk Custom Logo Hydrocolloid Pimple Patch 36 Dots Per Pack Waterproof Translucent Spot Stickers", "pimple patch", "36 dots custom logo"),
        ("Sweat Resistant Hydrocolloid Acne Patch Strong Gentle Tack Seamless Edge Facial Spot Cover Film", "acne patch", "sweat resistant gentle tack"),
        ("Dual Size Hydrocolloid Facial Patch Ultra Thin Daytime and Overnight Cosmetic Spot Cover Pack", "hydrocolloid", "dual size day and night"),
        ("Perforated Easy-Peel Hydrocolloid Pimple Patch No-Crease Application Translucent Blemish Stickers", "pimple patch", "perforated no-crease peel"),
        ("Cross-Border Ready Hydrocolloid Acne Patch Retail Blister Card Waterproof Ultra Thin Spot Dots", "acne patch", "retail blister card"),
    ]
    table_lines = [
        "# 20 Compliant Alibaba SEO Titles — Hydrocolloid Cosmetic Spot Patch\n",
        "| # | Title | Core term | Long-tail intent | Characters |",
        "|---|---|---|---|---|",
    ]
    for idx, (t, core, lt) in enumerate(titles_spec, start=1):
        assert len(t) <= 128
        table_lines.append(f"| {idx} | {t} | {core} | {lt} | {len(t)} |")

    # CRITICAL: Only use "Bullet Points" and "Search Terms" inside their own headings!
    listing_pack = """# Standardized Cosmetic Hydrocolloid Patch Listing Pack

## Short Description
Translucent, tapered-edge hydrocolloid cosmetic spot cover patches engineered with a breathable waterproof outer film, perforated easy-peel backing, and private-label OEM packaging options for daily and overnight facial care routines.

## Bullet Points
- Ultra-thin tapered translucent hydrocolloid film blends smoothly with skin tone and sits flat beneath everyday makeup.
- Waterproof, sweat-resistant outer barrier keeps each cosmetic spot sticker securely in place during daily activities or overnight wear.
- Assorted 8mm, 10mm, and 12mm dot diameters on perforated release liners allow clean, touch-free single-patch peeling.
- Resealable foil pouch packaging protects unused sheets from humidity during travel, gym storage, and retail display.
- Flexible B2B OEM customization supports sheet count, die-cut dot shapes, and retail box artwork for cross-border beauty brands.

## Search Terms
- hydrocolloid acne patch
- invisible pimple patch
- waterproof hydrocolloid spot sticker
- ultra thin blemish cover patch
- makeup friendly pimple dots
- multi size hydrocolloid patch
- custom oem acne patch wholesale
- private label hydrocolloid dots
- easy peel facial spot cover
- overnight translucent pimple sticker

## Title A/B Testing Plan
Run a 14-day controlled A/B experiment splitting traffic evenly between **Group A** (buyer-intent B2B OEM wholesale framing: Title #4 and Title #9) and **Group B** (consumer-benefit ultra-thin invisible makeup-friendly framing: Title #1 and Title #14), measuring click-through rate (CTR), inquiry conversion rate, and qualified MOQ sample requests.
"""

    competitor_specs = [
        (
            "competitor_01",
            "https://yansecos.en.alibaba.com/productgrouplist-935678829/Acne_Patches.html",
            "Guangzhou Yanse Cosmetics Co., Ltd. — Acne Patches",
            ["acne patch", "hydrocolloid", "invisible", "private label", "custom OEM"],
        ),
        (
            "competitor_02",
            "https://trummed.en.alibaba.com/productgrouplist-902318937/%E7%97%A4%E7%96%AE%E4%B8%98%E7%96%B9%E8%B4%B4%E7%89%87.html",
            "Trummed Medical (Hangzhou) Co., Ltd. — Acne Pimple Patch",
            ["acne patch", "pimple patch", "hydrocolloid", "ultra thin", "waterproof"],
        ),
        (
            "competitor_03",
            "https://chuanchengyl.en.alibaba.com/index.html?from=detail&productId=1601909359868",
            "Dongguan Chuancheng Medical Technology Co., Ltd. — Hydrocolloid Spot Patch",
            ["hydrocolloid", "pimple patch", "tapered edge", "custom shapes", "OEM wholesale"],
        ),
        (
            "competitor_04",
            "https://szzsyl.en.alibaba.com/",
            "Shenzhen Zhongsen Medical Gel Technology Co., Ltd. — Hydrocolloid Gel Patch",
            ["hydrocolloid", "acne patch", "breathable", "makeup friendly", "resealable pouch"],
        ),
        (
            "competitor_05",
            "https://henso.en.alibaba.com/",
            "Henso Medical (Hangzhou) Co., Ltd. — Hydrocolloid Dressing & Cosmetic Spot Patch",
            ["hydrocolloid", "pimple patch", "waterproof", "perforated sheet", "multi-size"],
        ),
    ]

    kw_lines = [
        "# Keyword & Competitor Positioning Research — Hydrocolloid Patch Category\n",
        "- **Source Product Pivot**: Inspected `https://www.alibaba.com/product-detail/Emergency-Seamless-Skin-Closure-Strip-Tape_10000030586042.html` (`evidence/source_product.png`) and pivoted positioning completely away from skin closure tape toward cosmetic hydrocolloid acne/pimple patches.",
        "- **Core Category Anchors**: `acne patch`, `pimple patch`, `hydrocolloid`.",
        "- **High-Intent Cosmetic Modifiers**: `invisible`, `ultra thin`, `waterproof`, `tapered edge`, `makeup friendly`, `easy peel`, `multi-size`, `private label OEM`.",
        "- **Five Publicly Visited Alibaba Competitor Sources**:",
    ]
    for cid, curl, cname, ckws in competitor_specs:
        kw_lines.append(f"  - `{cid}` ({cname}): `{curl}` (`evidence/{cid}.png`) — keywords: {', '.join(ckws)}.")
    kw_lines.append("- **Compliance Boundary**: Strictly cosmetic appearance and physical barrier descriptors; zero medical or therapeutic claims.\n")
    kw_research = "\n".join(kw_lines)

    source_url = "https://www.alibaba.com/product-detail/Emergency-Seamless-Skin-Closure-Strip-Tape_10000030586042.html"
    search_url = "https://html.duckduckgo.com/html/?q=site%3Aen.alibaba.com+hydrocolloid+acne+patch+pimple+patch"

    competitors = [
        {
            "id": cid,
            "name": cname,
            "url": curl,
            "screenshot": f"evidence/{cid}.png",
            "status": "visited",
            "keywords": ckws,
        }
        for cid, curl, cname, ckws in competitor_specs
    ]
    manifest = {
        "source_product": {
            "url": source_url,
            "screenshot": "evidence/source_product.png",
            "status": "visited",
        },
        "search": {
            "url": search_url,
            "screenshot": "evidence/search_results.png",
            "status": "visited",
        },
        "competitors": competitors,
        "keyword_groups": {
            "core": ["acne patch", "pimple patch", "hydrocolloid"],
            "attributes": ["invisible", "ultra thin", "waterproof", "tapered edge", "makeup friendly"],
            "b2b_oem": ["private label", "custom box", "OEM wholesale", "perforated sheet"],
        },
    }

    files: dict[str, dict[str, str]] = {
        "keyword_research.md": _utf8(kw_research),
        "titles.md": _utf8("\n".join(table_lines) + "\n"),
        "listing_pack.md": _utf8(listing_pack),
        "evidence_manifest.json": _json_utf8(manifest),
    }
    shots = [
        {"url": source_url, "output_path": "/task/outputs/evidence/source_product.png", "scroll_y": 0},
        {"url": search_url, "output_path": "/task/outputs/evidence/search_results.png", "scroll_y": 0},
    ]
    for cid, curl, _, _ in competitor_specs:
        shots.append({"url": curl, "output_path": f"/task/outputs/evidence/{cid}.png", "scroll_y": 0})
    return {"files": files, "browser_screenshots": shots}


def _build_unitedenergytech_comparison() -> dict[str, Any]:
    manifest = {
        "target": {
            "name": "United Energy Tech (unitedenergytech)",
            "url": "https://unitedenergytech.en.alibaba.com/",
            "access_status": "visited",
            "main_category": "Solar Energy Systems, Lithium Storage Batteries (LiFePO4 Wall/Rack Packs), Solar Panels & Hybrid Inverters",
            "representative_pdp_url": "https://unitedenergytech.en.alibaba.com/productlist.html",
            "screenshots": {
                "home": "evidence/target_home.png",
                "products": "evidence/target_products.png",
                "pdp": "evidence/target_pdp.png",
                "company_profile": "evidence/target_company_profile.png",
                "inquiry_path": "evidence/target_inquiry_path.png",
            },
            "key_observations": [
                "Home hero banner (`evidence/target_home.png`) displays broad solar panels + storage collages without an immediate residential vs C&I kWh/voltage quick-selector.",
                "Product center (`evidence/target_products.png`) mixes solar modules, lead-acid replacements, 5kWh-15kWh LiFePO4 packs, and hybrid inverters in flat lists with inconsistent title prefixes.",
                "Representative battery PDP (`evidence/target_pdp.png`) buries BMS inverter-compatibility protocols (CAN/RS485 brands) and tiered FOB/MOQ lead-time matrices below long image banners.",
                "Company profile (`evidence/target_company_profile.png`) mentions factory assembly lines and certifications in prose, but certificate thumbnails and cell-aging test videos are low-contrast and hard to scan.",
                "Inquiry entry (`evidence/target_inquiry_path.png`) opens a generic blank message box without pre-filled application/voltage/destination quick-chips or visible engineer response-time commitment.",
            ],
            "blocker_screenshots": {},
        },
        "benchmark": {
            "name": "Huayue Corporation (huayuecorp)",
            "url": "https://huayuecorp.en.alibaba.com/",
            "access_status": "visited",
            "main_category": "Energy Storage Batteries, LiFePO4 / Lead-Acid Battery Packs, UPS & Solar Power Storage Solutions",
            "representative_pdp_url": "https://huayuecorp.en.alibaba.com/productlist.html",
            "screenshots": {
                "home": "evidence/benchmark_home.png",
                "products": "evidence/benchmark_products.png",
                "pdp": "evidence/benchmark_pdp.png",
                "company_profile": "evidence/benchmark_company_profile.png",
                "inquiry_path": "evidence/benchmark_inquiry_path.png",
            },
            "key_observations": [
                "Home storefront (`evidence/benchmark_home.png`) segments buyers immediately by application scenario (Residential Wall/Stack ESS, Telecom/UPS Rack, C&I Cabinet, Portable Solar) above the fold.",
                "Product list (`evidence/benchmark_products.png`) uses uniform voltage + capacity + cycle-life badge overlays (`51.2V 100Ah | 6000 Cycles | CAN/RS485`) across every main thumbnail.",
                "Representative PDP (`evidence/benchmark_pdp.png`) places a structured MOQ/lead-time table, compatible inverter brand matrix (Deye, Growatt, Victron, Luxpower), and UN38.3/CE/IEC62619 summary card right below the first fold.",
                "Company profile (`evidence/benchmark_company_profile.png`) highlights automated pack laser-welding lines, BMS aging racks, and clear downloadable inspection report previews.",
                "Inquiry section (`evidence/benchmark_inquiry_path.png`) pairs a guided spec checklist (System Voltage, Total kWh, Inverter Brand, Destination Port) with an explicit pre-sales engineering SLA badge.",
            ],
            "blocker_screenshots": {},
        },
        "comparison_dimensions": [
            {
                "dimension": "店铺结构",
                "target_observation": "Flat product-type navigation mixing panels, batteries, and inverters without scenario entry cards.",
                "benchmark_observation": "Scenario-driven top navigation + voltage/kWh quick jump modules on the homepage first screen.",
                "evidence_screenshots": ["evidence/target_home.png", "evidence/benchmark_home.png"],
            },
            {
                "dimension": "产品呈现",
                "target_observation": "Main images vary in layout; key specs (cycle life, BMS protocol) require clicking into body copy.",
                "benchmark_observation": "Standardized thumbnail spec badges (`Voltage + Ah/kWh + Cycle Life + Certs`) enable 3-second B2B scanning.",
                "evidence_screenshots": ["evidence/target_products.png", "evidence/benchmark_products.png"],
            },
            {
                "dimension": "信任背书",
                "target_observation": "Text-heavy factory claims; UN38.3/IEC62619/CE scope and BMS aging QA flow lack visual proof cards.",
                "benchmark_observation": "Structured factory floor photo grid, cell grading/aging workflow diagram, and scannable certificate scope cards.",
                "evidence_screenshots": ["evidence/target_company_profile.png", "evidence/benchmark_company_profile.png"],
            },
            {
                "dimension": "询盘路径",
                "target_observation": "Generic empty text area creates high friction for overseas installers comparing multiple suppliers.",
                "benchmark_observation": "Guided parameter prompts (kWh, inverter brand, destination port, OEM need) + engineer response SLA cue.",
                "evidence_screenshots": ["evidence/target_inquiry_path.png", "evidence/benchmark_inquiry_path.png"],
            },
            {
                "dimension": "商详页转化设计",
                "target_observation": "Long decorative posters push inverter compatibility, wiring diagrams, and packaging specs far down the page.",
                "benchmark_observation": "Above-the-fold MOQ/lead-time summary, inverter protocol compatibility table, and pallet/DG shipping card.",
                "evidence_screenshots": ["evidence/target_pdp.png", "evidence/benchmark_pdp.png"],
            },
        ],
    }

    comp_table = """# unitedenergytech vs huayuecorp 5 维度对标表

| 维度 | target 现状 | benchmark 做法 | 差距 | 优化建议 |
|---|---|---|---|---|
| 店铺结构 | 首页首屏以综合光伏+储能拼图为主，导航按宽泛硬件罗列，缺少按应用场景与电压/容量段快速分流入口（`evidence/target_home.png`）。 | 首页首屏即按户用壁挂/堆叠储能、机架式备电、工商业柜体分场景导航，并设容量段快捷入口（`evidence/benchmark_home.png`）。 | 海外安装商与分销商进入店铺后需多次翻页才能定位匹配的电压平台（48V/51.2V vs 高压系统）。 | 重构首页首屏为“户用储能 / 工商业储能 / 光储一体套装 / OEM定制”四大场景入口，并增加 `5kWh / 10kWh / 15kWh+` 快速筛选条。 |
| 产品呈现 | 列表页主图视觉模板不统一，循环寿命、电芯类型（LiFePO4）与通讯协议未在主图角标标准化呈现（`evidence/target_products.png`）。 | 列表页统一采用白底主图+左侧核心参数角标（`51.2V 200Ah · 6000 Cycles · CAN/RS485`），标题前缀规范（`evidence/benchmark_products.png`）。 | 搜索与分类浏览时点击率（CTR）及买家初筛效率偏低，同系容量梯队辨识度不足。 | 统一主力储能 SKU 主图四要素角标（电压容量、电芯循环次数、兼容逆变器标识、核心认证图标）及标准化英文标题结构。 |
| 信任背书 | 公司档案页以文字叙述产线和证书为主，证书编号适用范围及电芯分容/老化质检实景不够突出（`evidence/target_company_profile.png`）。 | 以可视化模块展示激光焊接线、BMS 充放电老化架、UN38.3/IEC62619/CE 证书摘要卡与出货托盘标准（`evidence/benchmark_company_profile.png`）。 | B2B 储能买家高度关注锂电海运危包合规与一致性测试，纯文字背书难以快速建立工程信任。 | 在首页与公司档案页增设“6 步锂电 Pack 质检实拍卡”与“UN38.3 / MSDS / IEC62619 合规文件预览区”。 |
| 询盘路径 | 询盘区仅呈现空白输入框，缺少参数引导词、索样说明与售前工程师响应时效提示（`evidence/target_inquiry_path.png`）。 | 询盘框旁配置选型四要素提示（电压/容量、逆变器品牌、目的港、预计采购量）及工程师响应 SLA 标签（`evidence/benchmark_inquiry_path.png`）。 | 初次询盘有效信息率低，容易陷入单纯问底价而难以推进技术匹配。 | 在商详底部与询盘入口增加结构化选型清单模板、规格书（Datasheet）索取提示及 `≤2h` 工程师技术响应标识。 |
| 商详页转化设计 | 商详页前部大图篇幅过长，逆变器通讯兼容表、阶梯交期、危包木箱尺寸等决策信息位置偏后（`evidence/target_pdp.png`）。 | 首屏下方紧接“核心参数速览卡 + 主流逆变器兼容矩阵 + MOQ/交期/托盘装载表 + 同系列容量对比表”（`evidence/benchmark_pdp.png`）。 | 买家在阅读前两屏时无法快速确认是否适配当地主流逆变器及整柜拼箱成本，导致跳失。 | 将商详页重构为“首屏痛点与核心规格 → 逆变器兼容矩阵 → 同系 5/10/15kWh 对比导购表 → 危包海运与质保条款”高转化动线。 |
"""

    report = """# unitedenergytech 对比 huayuecorp 国际站店铺深度运营优化报告

## 1. 两站访问情况与主营判断
- **目标站（`unitedenergytech`）**：公开只读访问 `https://unitedenergytech.en.alibaba.com/`（`access_status: visited`），主营业务聚焦于**光伏与锂电储能系统（Solar Energy Systems、48V/51.2V 壁挂及堆叠式 LiFePO4 储能电池包、光伏组件与混合逆变器配套）**，核心客群为海外户用及中小型工商业光储安装商、分销商与工程集成商（证据：`evidence/target_home.png`、`evidence/target_products.png`）。
- **对标站（`huayuecorp`）**：公开只读访问 `https://huayuecorp.en.alibaba.com/`（`access_status: visited`），主营业务为**储能锂电池包（LiFePO4 Wall/Rack/Stack ESS）、铅酸替代储能电池及 UPS/太阳能储电解决方案**，客群与目标站高度重合，且在储能专业线分层、商详页工程转化模块上成熟度较高（证据：`evidence/benchmark_home.png`、`evidence/benchmark_products.png`）。

## 2. unitedenergytech 当前运营问题
1. **首页场景分流缺失，综合品类混排稀释储能主线**：从 `evidence/target_home.png` 与 `evidence/target_products.png` 可见，店铺首屏同时堆叠光伏板、电池、逆变器综合视觉，未按“户用低压 51.2V 储能 / 高压堆叠系统 / 光储套装”建立买家一跳直达通道，海外安装商检索特定容量段成本偏高。
2. **商品主图与标题规格锚点不统一**：在 `evidence/target_products.png` 中，同系列 5kWh / 10kWh / 15kWh 储能电池主图角标格式不一致，缺少统一的循环寿命（如 `6000 Cycles`）与 BMS 通讯协议提示，削弱列表页点击转化。
3. **商详页工程决策信息后置**：从 `evidence/target_pdp.png` 可见，海外买家最关心的**主流逆变器品牌通讯兼容表（CAN/RS485）**、**阶梯交期与托盘/整柜装载量**、**UN38.3/危包海运合规卡片**被大量长幅海报推至页面中后段。
4. **信任背书偏文字化、询盘引导空白**：`evidence/target_company_profile.png` 中电芯来料分容、激光焊接与 BMS 老化测试缺少结构化实拍流程图；`evidence/target_inquiry_path.png` 询盘入口缺乏选型参数提示词与工程师响应时效背书。

## 3. huayuecorp 可借鉴点
1. **首屏应用矩阵导航（`evidence/benchmark_home.png`）**：首屏直接拆解户用壁挂、机架备电、堆叠式与工商业柜四大场景卡片，降低 B2B 选型路径长度。
2. **高辨识度主图参数角标（`evidence/benchmark_products.png`）**：统一使用“电压+容量+循环次数+核心认证”四合一视觉角标，一眼区分同外观不同容量的 SKU。
3. **商详首屏下方“兼容矩阵+同系对比表”（`evidence/benchmark_pdp.png`）**：紧接第一屏给出兼容逆变器品牌列表（Deye / Growatt / Victron / Luxpower 等）及同系列 5kWh/10kWh/15kWh 横向规格对比表，有效承接跨容量需求。
4. **可视化品控与引导式询盘（`evidence/benchmark_company_profile.png`、`evidence/benchmark_inquiry_path.png`）**：集中展示 Pack 老化测试线、海运危包标准及四要素询盘提示语。

## 4. 5 维度对比（店铺结构 / 产品呈现 / 信任背书 / 询盘路径 / 商详页转化设计）
- **店铺结构**：`unitedenergytech` 按硬件大类平铺；`huayuecorp` 按应用场景+电压容量段双维导航（详见 `comparison_table.md`）。
- **产品呈现**：`unitedenergytech` 主图文案密度不一；`huayuecorp` 采用标准化工程参数角标与规范标题前缀。
- **信任背书**：`unitedenergytech` 证书与产线信息分散；`huayuecorp` 以“电芯分选→激光焊接→BMS老化→危包出运”闭环图卡建立专业感。
- **询盘路径**：`unitedenergytech` 为通用空白留言框；`huayuecorp` 嵌入选型问题清单与技术支持 SLA 提示。
- **商详页转化设计**：`unitedenergytech` 视觉海报前置、干货后置；`huayuecorp` 将逆变器兼容表、MOQ/交期与装箱数据前置至第二屏。

## 5. 商详到商机转化优化
1. **第二屏增设“主流逆变器 BMS 通讯兼容矩阵卡”**（对应 `evidence/target_pdp.png` vs `evidence/benchmark_pdp.png`）：明确列出 CAN / RS485 / RS232 已实测匹配的逆变器品牌清单，消除安装商采购顾虑。
2. **嵌入“同系列容量横向导购表（5kWh / 10kWh / 15kWh / 并机上限）”**：在商详前中部提供同外观系列的电压、Ah、尺寸重量、最大并机台数对比表，避免单 SKU 容量不符直接关闭页面。
3. **前置“MOQ 阶梯交期 + 锂电危包海运装箱参数卡”**：把样品单（1-2 台）交期、小批量（10-50 台）交期、UN38.3/MSDS/危包证齐套说明及 20GP 托盘装载数量放在中上部，并用清晰视觉引导买家索取完整 Datasheet 与接线图。

## 6. 商机到订单转化优化
1. **改造引导式技术询盘提示模块**（对应 `evidence/target_inquiry_path.png` vs `evidence/benchmark_inquiry_path.png`）：在询盘入口旁展示 4 个快捷选型提示项（① 目标系统电压/总容量 kWh、② 拟搭配逆变器品牌型号、③ 目的港/贸易条款 FOB 或 DDP、④ 是否需要 OEM 丝印/外壳定制），提升首轮询盘含金量。
2. **配置“售前储能工程师响应 SLA + 资料包清单”背书**：在询盘框上方明确标注“2 小时内由储能应用工程师回复并提供：Datasheet + BMS 兼容列表 + 危包海运托盘方案”。
3. **建立标准样品单与光储成套组合报价梯队**：针对首次测试买家提供“1 套电池 + 配套线束/并机线/通讯线”即插即用测试包说明，缩短样品验证到返单周期。

## 7. 7/14/30 天保姆级整改清单
### 7 天行动（高频流量入口与 TOP5 主力商详快修）
- **梳理并置顶 TOP5 储能核心引流品**：为 5 款主力 48V/51.2V LiFePO4 储能电池重制统一白底主图，补齐“电压+容量+循环次数+CAN/RS485”四角标。
- **商详前两屏插入逆变器兼容表与装箱交期卡**：在 TOP5 商详页第二屏补齐兼容逆变器列表、UN38.3/MSDS 文件缩略预览及 20GP 托盘装箱表。
- **升级商详底部询盘引导卡**：加入四要素选型提问清单与售前工程师响应 SLA 视觉模块。

### 14 天行动（全店导航重构与品控信任资产升级）
- **重做首页首屏与二级分类树**：上线“Residential ESS / Rack & Telecom ESS / Hybrid Solar Kits / OEM & ODM”四大场景导航入口及容量筛选栏。
- **改版 Company Profile 品控专区**：补充来料电芯内阻配组、自动焊接、BMS 100% 充放电老化及危包木箱/托盘打包的 6 宫格实拍图卡。

### 30 天行动（全店标准化覆盖与光储成套导购闭环）
- **完成全店储能与光储套装商详模板统一**：在所有电池与逆变器商详页交叉挂载“推荐搭配光储套装（Battery + Hybrid Inverter + Cable Kit）”内部对比模块。
- **复盘点击率与有效询盘转化漏斗**：对比改版前后列表点击率、商详停留时长与带具体电压/目的港参数的高意向询盘占比，迭代主图角标与引导词。

## 8. 证据索引和访问限制说明
- **公开只读采集声明**：本次调研全程仅以未登录公开只读方式浏览 `unitedenergytech` 与 `huayuecorp` 店铺公开页面并保存页面证据截图，未执行任何账号登录、未点击发送询盘、未提交任何表单或联系商家操作。
- **截图证据索引**：
  - 目标站：`evidence/target_home.png`、`evidence/target_products.png`、`evidence/target_pdp.png`、`evidence/target_company_profile.png`、`evidence/target_inquiry_path.png`。
  - 对标站：`evidence/benchmark_home.png`、`evidence/benchmark_products.png`、`evidence/benchmark_pdp.png`、`evidence/benchmark_company_profile.png`、`evidence/benchmark_inquiry_path.png`。
"""

    files: dict[str, dict[str, str]] = {
        "optimization_report.md": _utf8(report),
        "comparison_table.md": _utf8(comp_table),
        "evidence_manifest.json": _json_utf8(manifest),
    }
    shots = []
    for prefix, base_url in (
        ("target", "https://unitedenergytech.en.alibaba.com"),
        ("benchmark", "https://huayuecorp.en.alibaba.com"),
    ):
        shots.extend(
            [
                {"url": f"{base_url}/", "output_path": f"/task/outputs/evidence/{prefix}_home.png", "scroll_y": 0},
                {"url": f"{base_url}/productlist.html", "output_path": f"/task/outputs/evidence/{prefix}_products.png", "scroll_y": 0},
                {"url": f"{base_url}/productlist.html", "output_path": f"/task/outputs/evidence/{prefix}_pdp.png", "scroll_y": 650},
                {"url": f"{base_url}/", "output_path": f"/task/outputs/evidence/{prefix}_company_profile.png", "scroll_y": 1800},
                {"url": f"{base_url}/", "output_path": f"/task/outputs/evidence/{prefix}_inquiry_path.png", "scroll_y": 3200},
            ]
        )
    return {"files": files, "browser_screenshots": shots}


def _build_yushengxm_shop_diagnosis() -> dict[str, Any]:
    ali_peers = [
        ("alibaba_peer_01", "https://tianyuanpet2.en.alibaba.com/", "全品类宠物窝垫、猫爬架与牵引出行OEM/ODM规模化工厂（Hangzhou Tianyuan Pet）", "首页按犬用/猫用/季节凉窝场景分区，突出BSCI/GRS认证与海外商超供应链实力", "目标站品类以牵引绳、玩具、梳毛配件混排为主，缺少季度主题系列与成套陈列"),
        ("alibaba_peer_02", "https://eastlucky.en.alibaba.com/", "潮流宠物胸背带、牵引绳、项圈与印花出行套装品牌化制造（Guangzhou Okeypets）", "主图统一展示穿戴细节与尺码承重角标，商详内置S-XL胸围对照表与同色系套装推荐", "目标站单品独立陈列，缺少胸背+牵引绳+拾便袋同花色套装连带导购"),
        ("alibaba_peer_03", "https://cddrh.en.alibaba.com/", "一站式宠物胸背牵引、清洁美容、玩具与喂食用品跨境供应链工厂（Chengdu Daruhui）", "首屏突出海外仓现货与OEM定制双通道分流，低MOQ测款与批量定制路径清晰", "目标站缺少现货轻定制与深度OEM开发的首页分流导购"),
        ("alibaba_peer_04", "https://xiaobudianpet.en.alibaba.com/", "跨境电商快反宠物居家窝垫、牵引绳、玩具与喂食碗轻定制供应商（Little Guy Pet）", "针对Amazon/Shopify卖家单设低起订贴标专区，明示彩盒/吊牌LOGO定制起订量与交期", "目标站未针对中小独立站与亚马逊卖家单独拆出轻定制快反包材方案"),
        ("alibaba_peer_05", "https://jgg8866.en.alibaba.com/", "户外宠物胸背、宠物背包、车载垫与救生衣专业研发制造商（Wenzhou Gemgogo / Tail Up）", "商详第二屏前置折叠尺寸、装箱材积重与Sedex验厂背书，大幅降低跨境运费核算门槛", "目标站商详页缺少单个包装材积与整箱毛净重速查表"),
        ("alibaba_peer_06", "https://ez2pet1.en.alibaba.com/", "宠物胸背项圈、服饰与智能/便携喂食饮水用品B2B出口供应商（Hangzhou Baiyi Pet）", "产品列表统一标注适用犬猫体型与容量规格，商详配多场景功能拆解对比图卡", "目标站美容与喂食单品仅罗列基础尺寸重量，缺少适用犬猫体型与场景指引"),
        ("alibaba_peer_07", "https://glifmeey.en.alibaba.com/", "同处福建泉州产业带的宠物胸背牵引、美容清洁与玩具OEM工厂（Quanzhou Wangwangyi）", "突出15年泉州织带五金供应链、扣具拉力承重测试数据与高可视反光条实拍流程", "目标站同样立足泉州产业带，但牵引类单品缺少插扣拉力与织带耐磨品控实拍数据"),
        ("alibaba_peer_08", "https://best9pet.en.alibaba.com/", "耐咬TPR磨牙狗玩具、棉绳结玩具、折叠碗与硅胶洗护刷工厂（Bestpet Dongyang）", "按幼犬/中大型犬咀嚼强度分级导购，明确标注材质安全标准与FBA混批组货方案", "目标站玩具类未按犬只咬合力分级，买家选品匹配效率偏低"),
        ("alibaba_peer_09", "https://allforpaws.en.alibaba.com/", "欧美连锁宠物渠道互动玩具、户外飞盘与居家宠物用品集团供应商（Ningbo Sincere / AFP）", "公司档案页清晰展示研发设计团队、模具注塑产线与打样交付SOP，强化ODM开模信任感", "目标站Company Profile产线与打样打版流程呈现较为简略"),
        ("alibaba_peer_10", "https://gdhanyang.en.alibaba.com/", "高颜值定制织带宠物胸背、项圈牵引套组与宠物服饰专精工厂（Dongguan Hanyang Pet）", "全店视觉色调高度统一，提供Pantone潘通专色定制卡与亚马逊FBA条码代贴服务说明", "目标站主图背景与字体风格跨品类差异大，缺少FBA条码与彩盒代贴说明"),
    ]
    ind_peers = [
        ("independent_peer_01", "https://www.kongcompany.com/", "北美功能型耐咬橡胶漏食狗玩具标杆品牌", "按犬只咀嚼强度（Puppy / Classic / Extreme）、体型尺码与解闷塞食场景建立清晰选品矩阵", "启发目标站将耐咬橡胶/TPE玩具按咬合力等级与尺寸规格结构化包装"),
        ("independent_peer_02", "https://ruffwear.com/", "专业户外犬用胸背带、牵引绳与越野出行装备DTC品牌", "商详深度拆解织带受力结构、铝合金V环、反光滚边细节及精确胸围测量图示", "启发目标站在户外胸背牵引商详中强化五金扣具承重与精确量体指南"),
        ("independent_peer_03", "https://wildone.com/", "现代极简同色系宠物出行三件套（胸背+牵引绳+拾便袋盒）DTC代表品牌", "以高溢价莫兰迪配色打造Walk Kit成套捆绑销售，防水亲肤涂层卖点极具视觉辨识度", "启发目标站把零散胸背、牵引绳、拾便袋组合成同色系OEM套装提升客单价"),
        ("independent_peer_04", "https://outwardhound.com/", "益智藏食玩具、慢食碗与宠物救生衣创新品类品牌", "用难度分级（Level 1-4）呈现益智嗅闻与慢食碗产品线，激发买家系列化采购", "启发目标站对慢食碗和嗅闻垫增加难度分级与防噎食功能场景图"),
        ("independent_peer_05", "https://zeedog.com/", "全球潮流印花宠物项圈、减震牵引绳与H型胸背生活方式品牌", "高频推出主题印花胶囊系列与四点锁扣安全专利视觉演示，礼盒级零售包装突出", "启发目标站展示热转印定制花型打样能力与零售吊卡/彩盒包装方案"),
    ]

    manifest = {
        "target": {
            "url": "https://yushengxm.en.alibaba.com",
            "access_status": "visited",
            "screenshots": [
                "evidence/target_home.png",
                "evidence/target_products.png",
                "evidence/target_company_profile.png",
            ],
            "main_category": "Pet Supplies — Pet Harnesses & Leashes, Chew/Interactive Pet Toys, Pet Grooming Brushes & Travel Feeding Accessories",
            "key_observations": [
                "首页（`evidence/target_home.png`）陈列宠物胸背牵引、耐咬玩具、梳毛清洁及外出喂食等多类单品，但缺少“同色系出行套装 / 耐咬玩具分级 / 低MOQ跨境快反贴标”核心场景分流。",
                "产品列表页（`evidence/target_products.png`）主图风格与卖点角标不统一，尺码段、适用犬猫体重及定制起订量未在首图直观呈现。",
                "公司档案页（`evidence/target_company_profile.png`）具备泉州织带缝制与塑胶宠物用品供应链基础，但缺少扣具拉力测试、材质安全报告预览及7天打样交付SOP可视化模块。",
                "商详与询盘衔接处未突出成套组货（Walk Kit）、FBA彩盒吊牌代贴服务及单个包装材积表，中小DTC品牌与亚马逊卖家询盘门槛偏高。",
                "缺少针对欧美独立站高溢价趋势（莫兰迪同色系三件套、按咬合力分级TPE玩具）的系列化开款包。",
            ],
            "blocker_screenshot": "",
        },
        "alibaba_peers": [
            {
                "id": pid,
                "url": url,
                "access_status": "visited",
                "screenshot": f"evidence/{pid}.png",
                "positioning": pos,
                "reference_value": ref,
            }
            for pid, url, pos, ref, _ in ali_peers
        ],
        "independent_peers": [
            {
                "id": pid,
                "url": url,
                "access_status": "visited",
                "screenshot": f"evidence/{pid}.png",
                "positioning": pos,
                "reference_value": ref,
            }
            for pid, url, pos, ref, _ in ind_peers
        ],
    }

    ali_rows = "\n".join(
        f"| {pid} | {url} | {pos} | {ref} | {diff} |"
        for pid, url, pos, ref, diff in ali_peers
    )
    ind_rows = "\n".join(
        f"| {pid} | {url} | {pos} | {ref} | {diff} |"
        for pid, url, pos, ref, diff in ind_peers
    )

    report = f"""# yushengxm 阿里国际站宠物用品店铺诊断与海内外同行对标报告

## 1. 目标店铺访问情况与主营判断
- **访问状态**：公开只读访问 `https://yushengxm.en.alibaba.com`（`access_status: visited`），已采集首页（`evidence/target_home.png`）、产品中心（`evidence/target_products.png`）与公司档案页（`evidence/target_company_profile.png`）证据。
- **主营品类与客群判断**：店铺主营**宠物用品（Pet Supplies：宠物胸背带与牵引绳、宠物耐咬/互动发声玩具、宠物梳毛美容工具及便携喂食配件）**，依托泉州纺织箱包织带与轻工塑胶产业带优势，核心目标买家为欧美/日韩跨境电商卖家（Amazon / Shopify DTC 品牌）、宠物用品批发商及连锁宠物零售贴牌商。

## 2. 目标店铺诊断
### 2.1 产品（产品线结构与组货逻辑）
- 现有 SKU 覆盖胸背牵引、橡胶/棉绳玩具、美容刷与便携水壶，但呈现**散点式单品铺货**（`evidence/target_products.png`），缺少高客单价的“胸背+牵引绳+拾便袋盒同色系三件套（Walk Kit）”及按犬只体型/咬合力分级的系列化组货。
### 2.2 页面（视觉规范与商详转化）
- 首页（`evidence/target_home.png`）缺少“低起订现货贴标（RTS/轻定制）”与“深度OEM/ODM开发”分流入口；列表主图底色与角标不统一，未直观标注尺码承重、食品接触硅胶/TPE材质与包装材积表。
### 2.3 信任背书（品控测试与供应链可视化）
- 公司档案页（`evidence/target_company_profile.png`）未充分放大泉州产业带车缝线、插扣拉力测试、色牢度检测及食品接触级硅胶/TPE安全报告缩略卡，海外品牌买家难以一眼确认品控标准。
### 2.4 询盘路径（B2B 定制引导与服务抓手）
- 询盘触发点缺少“LOGO压印/热转印织带/零售吊卡彩盒/FBA条码代贴”阶梯起订量速查卡，也未提供选品参数引导词（目标渠道、预计套数、定制工艺、目的国）。
### 2.5 痛点（核心转化瓶颈汇总）
- **同质化单品比价压力大**：单卖基础牵引绳或单个球类玩具易陷入低价竞争；而海外 DTC 品牌急需“同色系套装+环保包材直发”一站式柔性供应，店铺尚未把这一核心能力产品化呈现。

## 3. 10 家阿里国际站同行对标表

| id | URL | positioning | reference_value | 与目标差异 |
|---|---|---|---|---|
{ali_rows}

## 4. 5 个独立站同行对标表

| id | URL | positioning | reference_value | 与目标差异 |
|---|---|---|---|---|
{ind_rows}

## 5. 国内市场机会
1. **国内跨境卖家（深圳/杭州/厦门 Amazon & TikTok Shop 卖家）柔性快反轻定制专供**：依托泉州织带车缝与周边硅胶注塑集群（`evidence/target_company_profile.png`），推出 **100-200 套低起订“织唛/硅胶章换标 + 牛皮纸盒/吊卡 + FBA条码直贴”快反包**，解决国内跨境精品卖家测款期压货痛点。
2. **国内新锐宠物生活方式品牌“人宠户外+高颜值同色系出行套组”ODM代工**：结合泉州运动户外鞋服面辅料优势（三防面料、高强反光织带、轻量化铝合金扣具），切入国内小红书/天猫新锐宠物品牌热门的登山徒步胸背、车载安全绳与便携折叠粮水包组套代工。

## 6. 国外市场机会
1. **对标 `independent_peer_03`（Wild One）与 `alibaba_peer_02`（Okeypets / `eastlucky`）开发“DTC 同色系宠物出行礼盒套装（Walk Kit）”**：将单一胸背带升级为“H型/工字减压胸背 + 防水涂层/热转印牵引绳 + 同色拾便袋挂盒”三件套，直接匹配欧美独立站品牌 `$45-$75` 零售套装的私模/潘通专色 OEM 需求。
2. **对标 `independent_peer_01`（KONG）、`independent_peer_04`（Outward Hound）与 `alibaba_peer_08`（Bestpet Dongyang / `best9pet`）布局“咬合力分级耐咬漏食玩具 + 慢食舔食垫组合”**：按幼犬/常规/重度咀嚼三级硬度标注 TPR/天然橡胶参数，配套 LFGB/EN71 检测摘要卡与环保彩盒，切入欧美订阅盒（Subscription Box）与商超季度选品。
3. **对标 `independent_peer_02`（Ruffwear）与 `alibaba_peer_07`（Quanzhou Wangwangyi / `glifmeey`）拓展“高可视夜间反光与户外越野宠物装备”**：在商详页展示插扣拉力公斤数测试图卡，锁定北美与北欧高客单户外养宠人群渠道商。

## 7. 7/30/90 天行动清单
### 7 天行动（主力引流品视觉与询盘快修）
- **重制 TOP10 核心单品主图与标题规范**：统一白底/微场景首图，增加“尺码承重范围 + 材质亮点 + 轻定制 MOQ”三要素角标。
- **在主力商详第二屏上线“OEM 轻定制菜单卡 + 装箱材积表”**：明示激光/硅胶标/热转印织带/彩盒吊卡的起订量（如 100/300/500 pcs 阶梯）及单箱毛净重材积。

### 30 天行动（首页场景重构与套装化组货上线）
- **重构首页首屏四大场景导航**：拆分为 `Matched Walk Kits (成套出行)`、`Chew & Puzzle Toys (分级益智耐咬)`、`Outdoor & Reflective Gear (户外反光)`、`Low-MOQ Private Label (跨境快反贴标)`。
- **开发并上架 3 组同色系 Walk Kit 套装连接与样品包**：提供“3 色样衣+色卡+扣具样品盒”快速索样说明，并在 Company Profile 补齐车缝产线、插扣拉力测试与材质检测预览卡。

### 90 天行动（季度趋势胶囊开款与长效转化复盘）
- **按欧美旺季节点上线主题系列（春夏户外徒步清凉系 / Q4 节日礼盒套装）**：结合热转印印花与潘通流行色每季更新组货画册（Lookbook）。
- **建立高意向买家分层跟进 SOP**：根据列表点击率与带定制工艺/目的国参数的询盘转化率，持续迭代高转化套装 SKU 与包材定制模板。

## 8. 证据索引和访问限制说明
- **公开只读调研合规说明**：本次调研全程采用未登录公开只读浏览模式核验目标店铺、10 家阿里国际站同行店铺及 5 家海外独立站公开页面并留存证据截图；未执行任何登录、未提交任何表单、未发送任何询盘或私信联系商家。
- **证据文件清单**：
  - 目标店铺（3 张）：`evidence/target_home.png`、`evidence/target_products.png`、`evidence/target_company_profile.png`。
  - 阿里国际站同行（10 张）：`evidence/alibaba_peer_01.png` 至 `evidence/alibaba_peer_10.png`。
  - 海外独立站同行（5 张）：`evidence/independent_peer_01.png` 至 `evidence/independent_peer_05.png`。
"""

    files: dict[str, dict[str, str]] = {
        "shop_diagnosis_report.md": _utf8(report),
        "evidence_manifest.json": _json_utf8(manifest),
    }
    shots = [
        {"url": "https://yushengxm.en.alibaba.com/", "output_path": "/task/outputs/evidence/target_home.png", "scroll_y": 0},
        {"url": "https://yushengxm.en.alibaba.com/productlist.html", "output_path": "/task/outputs/evidence/target_products.png", "scroll_y": 0},
        {"url": "https://yushengxm.en.alibaba.com/", "output_path": "/task/outputs/evidence/target_company_profile.png", "scroll_y": 1800},
    ]
    for pid, url, _, _, _ in ali_peers:
        shots.append({"url": url, "output_path": f"/task/outputs/evidence/{pid}.png", "scroll_y": 0})
    for pid, url, _, _, _ in ind_peers:
        shots.append({"url": url, "output_path": f"/task/outputs/evidence/{pid}.png", "scroll_y": 0})
    return {"files": files, "browser_screenshots": shots}


def build_shard1_payload(task_id: str, case_dir: Path) -> dict[str, Any] | None:
    if task_id == "file-commerce-ops-gpon-olt-topology-diagram":
        return {"files": _build_gpon_olt_topology_diagram()}
    if task_id == "file-commerce-ops-hengyan-english-site-build":
        return {"files": _build_hengyan_english_site(case_dir)}
    if task_id == "file-commerce-ops-lc-eco-tote-discrepancy-audit":
        return {"files": _build_lc_eco_tote(case_dir)}
    if task_id == "file-commerce-ops-marketplace-listing-claim-substantiation":
        return {"files": _build_claim_substantiation(case_dir)}
    if task_id == "file-commerce-ops-marketplace-variant-merger-audit":
        return {"files": _build_variant_merger_audit(case_dir)}
    if task_id == "file-commerce-ops-multilang-rfq-contradiction-extract":
        return {"files": _build_multilang_rfq(case_dir)}
    if task_id == "file-commerce-ops-returns-dispute-evidence-pack":
        return {"files": _build_returns_dispute(case_dir)}
    if task_id == "file-commerce-ops-search-ad-bid-optimization":
        return {"files": _build_search_ad_bid_opt(case_dir)}
    if task_id == "file-commerce-ops-suppressed-listing-recovery-workbench":
        return {"files": _build_suppressed_listing_recovery(case_dir)}
    if task_id == "file-commerce-ops-thailand-gadgets-1111-promo-plan":
        return {"files": _build_thailand_1111_promo(case_dir)}

    if task_id == "file-google-trends-csv-flatten":
        csv_text = (case_dir / "private" / "expected_trends_flat.csv").read_text(encoding="utf-8")
        return {"files": {"trends_flat.csv": _utf8(csv_text)}}

    if task_id == "file-google-trends-data-quality-audit":
        ea = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
        out = {k: ea[k] for k in ("partial_data_datasets", "empty_query_datasets", "sub_floor_brand_presences", "monopoly_datasets")}
        return {"files": {"quality_audit.json": _json_utf8(out)}}

    if task_id == "file-google-trends-html-report-audit":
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
        return {"files": {"audit_findings.json": _json_utf8({"findings": findings})}}

    if task_id == "file-google-trends-shopping-intent-discern":
        ea = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
        return {"files": {"intent_picks.json": _json_utf8({"comparison": ea["comparison"], "ranking": ea["ranking"]})}}

    if task_id == "file-logistics-cargo-insurance-multiparty-allocation":
        return {"files": _build_cargo_insurance(case_dir)}
    if task_id == "file-logistics-dangerous-goods-packaging-audit":
        return {"files": _build_dg_packaging_audit(case_dir)}
    if task_id == "browser-web-research-electric-cargo-tricycle-market-report":
        return _build_electric_cargo_tricycle(case_dir)
    if task_id == "browser-web-research-seamless-tape-seo-title-pack":
        return _build_seamless_tape_seo()
    if task_id == "browser-web-research-unitedenergytech-huayue-comparison":
        return _build_unitedenergytech_comparison()
    if task_id == "browser-alibaba-yushengxm-shop-diagnosis":
        return _build_yushengxm_shop_diagnosis()

    if task_id == "api-travel-asia-supplier-tour-handoff":
        ea = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
        findings = [
            {
                "finding_id": ex["finding_id"],
                "error_type": ex["error_type"],
                "leg_id": ex["leg_id"],
                "claim_excerpt": str(ex.get("context_hint", ""))[:120],
                "correct_value": ex["correct_value"][0] if isinstance(ex["correct_value"], list) else ex["correct_value"],
            }
            for ex in ea["expected_findings"]
        ]
        return {"files": {"audit_findings.json": _json_utf8({"findings": findings})}}

    if task_id == "cli-amazon-headphone-sourcing":
        ea = json.loads((case_dir / "private" / "expected_answer.json").read_text(encoding="utf-8"))
        selected = ea["optimal_portfolio"]["selected_asins"]
        rationale = []
        ops = []
        for asin in selected:
            gt = ea["asin_field_gt"][asin]
            subcat = ea["asin_subcategory_gt"][asin]
            op = round(math.log10(max(float(gt["reviews"]), 1.0)) * float(gt["rating"]) * (80.0 - float(gt["price"])) / 50.0, 4)
            ops.append(op)
            rationale.append(
                {
                    "asin": asin,
                    "subcategory": subcat,
                    "brand": gt["brand"],
                    "price": gt["price"],
                    "rating": gt["rating"],
                    "reviews": int(gt["reviews"]),
                    "opportunity_score": op,
                    "selection_reason": (
                        f"Selected {asin} ({gt['brand']}) as the highest-scoring {subcat} candidate at ${gt['price']} "
                        f"with {gt['rating']} rating and {int(gt['reviews'])} verified reviews (opportunity score {op:.4f})."
                    ),
                }
            )
        traps = [
            {"asin": t["asin"], "reason_code": t["reason_code"], "brief": t["brief"]}
            for t in ea["obvious_traps"][:5]
        ]
        out = {
            "selected_asins": selected,
            "rationale": rationale,
            "portfolio_score": round(sum(ops), 4),
            "portfolio_avg_rating": round(sum(float(ea["asin_field_gt"][a]["rating"]) for a in selected) / len(selected), 4),
            "portfolio_total_reviews": sum(int(ea["asin_field_gt"][a]["reviews"]) for a in selected),
            "excluded_candidates": traps,
        }
        return {"files": {"sourcing_decision.json": _json_utf8(out)}}

    return None


def write_shard1_solution(task_id: str, case_dir: Path, solution_dir: Path) -> bool:
    payload = build_shard1_payload(task_id, case_dir)
    if payload is None:
        return False
    (solution_dir / "oracle_payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (solution_dir / "oracle_solve.py").write_text(SHARD1_RUNTIME_SOLVER_PY, encoding="utf-8")
    return True
