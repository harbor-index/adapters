#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent two-layer design for ALE's Mini Encabulator task.

Use the Python interpreter distributed with KiCad 10 or a system interpreter
with matching pcbnew bindings. The only design input is the public schematic.
No ALE reference files, other boards, or model outputs are read.
"""

import argparse
import json
import os
import shutil
import subprocess
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import pcbnew as k


def build(netlist, lib, output):
    board = k.CreateEmptyBoard()
    board.SetCopperLayerCount(2)
    mm = k.FromMM

    def vec(x, y):
        return k.VECTOR2I(mm(x), mm(y))

    # Route in board-relative millimetres; put the layout near the centre of an A4 sheet.
    ox, oy = 100, 72

    def pt(x, y):
        return vec(x + ox, y + oy)

    def edge(a, b):
        s = k.PCB_SHAPE(board)
        s.SetShape(k.SHAPE_T_SEGMENT)
        s.SetLayer(k.Edge_Cuts)
        s.SetWidth(mm(0.1))
        s.SetStart(pt(*a))
        s.SetEnd(pt(*b))
        board.Add(s)

    def label(msg, x, y, size=0.85):
        s = k.PCB_TEXT(board)
        s.SetText(msg)
        s.SetLayer(k.F_SilkS)
        s.SetTextSize(vec(size, size))
        s.SetTextThickness(mm(size * 0.16))
        s.SetPosition(pt(x, y))
        board.Add(s)

    outline = [
        (2, 0),
        (54, 0),
        (56, 2),
        (56, 38),
        (54, 40),
        (2, 40),
        (0, 38),
        (0, 2),
        (2, 0),
    ]
    for a, b in pairwise(outline):
        edge(a, b)

    # Hole spacing is specified in inches.
    hx, hy = 1.575 * 25.4 / 2, 1.26 * 25.4 / 2
    place = {
        "H1": (28 - hx, 20 - hy),
        "H2": (28 + hx, 20 - hy),
        "H3": (28 - hx, 20 + hy),
        "H4": (28 + hx, 20 + hy),
        "J1": (3.8, 22.3),
        "J2": (44.5, 17.46),
        "J3": (19, 34),
        "J4": (36, 5.9),
        "J5": (17.46, 5.9),
        "U1": (14, 20),
        "U2": (28.5, 20),
        "D1": (44, 10),
        "R1": (24, 13),
        "R2": (21, 28),
        "R4": (37, 11.5),
        "C1": (33.125, 15),
        "C2": (25.1, 28),
    }

    refs = {
        "H1": (3, 4),
        "H2": (53, 4),
        "H3": (3, 36),
        "H4": (53, 36),
        "J1": (5.07, 18.1),
        "J2": (49, 10.2),
        "J3": (20.27, 38.1),
        "J4": (37.27, 1.7),
        "J5": (20, 1.7),
        "U2": (28.5, 16.3),
        "C1": (33.125, 13.25),
        "R4": (37, 9.9),
    }

    label("VIN", 5.07, 27.0, 1.0)
    label("ISP", 45.77, 29.6, 1)
    label("BUTTON", 16, 38.1, 0.8)
    label("LED", 32.4, 5.9, 0.8)
    label("POT", 25.3, 5.9, 0.8)
    label("MINI  /  ENCABULATOR", 34.8, 34.7, 1.06)
    label("ATtiny85    +5V    REV 01", 34.8, 36.8, 0.82)
    label("+", 3.8, 20.53, 0.83)
    label("-", 6.34, 20.53, 0.83)
    label("S", 20, 11, 0.84)
    label("+", 17.46, 11, 0.84)
    label("-", 22.54, 11, 0.84)

    # Import each footprint from the official library and assign every pad from KiCad's own netlist.
    tree = ET.parse(netlist)
    info = {}
    pads = {}
    ports = {}
    for net in tree.findall("./nets/net"):
        name = net.get("name")
        ni = k.NETINFO_ITEM(board, name)
        board.Add(ni)
        info[name] = ni
        for node in net.findall("node"):
            pads[node.get("ref") + "." + node.get("pin")] = (name, node)

    components = tree.findall("./components/comp")
    if {part.get("ref") for part in components} != set(place):
        raise ValueError(
            "The schematic does not match the Mini Encabulator component list"
        )
    for part in components:
        ref = part.get("ref")
        fpname = part.findtext("footprint")
        library, mod = fpname.split(":")
        fp = k.FootprintLoad(str(lib / (library + ".pretty")), mod)
        if not fp:
            raise ValueError(f"Could not load {fpname} under {lib}")
        fp.SetFPIDAsString(fpname)
        fp.SetReference(ref)
        fp.SetValue(part.findtext("value"))
        for field in ["description", "datasheet"]:
            value = part.findtext(field)
            if value and value != "~":
                fp.SetField(field.capitalize(), value)
        fp.SetPosition(pt(*place[ref]))
        fp.SetPath(k.KIID_PATH("/" + part.findtext("tstamps")))
        fp.SetSheetname("/")
        fp.SetSheetfile("mini_encabulator.kicad_sch")
        txt = fp.Reference()
        txt.SetTextSize(vec(0.86, 0.86))
        txt.SetTextThickness(mm(0.135))
        if ref in refs:
            txt.SetPosition(pt(*refs[ref]))
        board.Add(fp)
        for pad in fp.Pads():
            number = pad.GetNumber()
            if not number:
                continue
            port = f"{ref}.{number}"
            name, node = pads[port]
            pad.SetNet(info[name])
            if node.get("pinfunction"):
                pad.SetPinFunction(node.get("pinfunction"))
            if node.get("pintype"):
                pad.SetPinType(node.get("pintype"))
            # U1 has two separate pads numbered 2, including the thermal tab.
            if port in ports:
                port += "b"
            pos = pad.GetPosition()
            ports[port] = (
                name,
                (round(k.ToMM(pos.x) - ox, 7), round(k.ToMM(pos.y) - oy, 7)),
            )

    def via(net, p, diam=0.75, drill=0.35):
        # PCB_VIA defaults to a through via. KiCad 10.0.0 omits VIATYPE_THROUGH.
        v = k.PCB_VIA(board)
        v.SetPosition(pt(*p))
        v.SetWidth(mm(diam))
        v.SetDrill(mm(drill))
        v.SetLayerPair(k.F_Cu, k.B_Cu)
        v.SetNet(info[net])
        board.Add(v)

    def route(*points, w=0.3, layer=k.F_Cu):
        """Named pads define a net; tuples specify explicit track corners."""
        names = {ports[p][0] for p in points if isinstance(p, str)}
        if len(names) != 1:
            raise ValueError(f"Route does not identify one net: {points}")
        net = info[next(iter(names))]
        coords = [ports[p][1] if isinstance(p, str) else p for p in points]
        for a, b in pairwise(coords):
            s = k.PCB_TRACK(board)
            s.SetLayer(layer)
            s.SetWidth(mm(w))
            s.SetStart(pt(*a))
            s.SetEnd(pt(*b))
            s.SetNet(net)
            board.Add(s)

    # Power: wide LM1117 bus, close VCC bypass, reverse-polarity protection for ISP supply.
    route("J1.1", (3.8, 24), (4.65, 24.85), (8.3, 24.85), "U1.3", w=0.75)
    route("U1.2", "U1.2b", w=0.85)
    route("U1.2b", (17.15, 13), (17.15, 9), (17.15, 6.21), "J5.1", w=0.62)
    route((17.15, 9), (32.0875, 9), (41.35, 9), "D1.1", w=0.48)
    route("R1.1", (22, 12), (18.15, 12), (17.15, 13), w=0.3)
    route("U2.8", "C1.1", (32.0875, 9), w=0.48)
    route("D1.2", (46.04, 10), (47.04, 11), "J2.2", w=0.42)

    # ADC from the pot, plus RC filter on the button.
    route("J5.2", (20, 17.865), (21.5, 19.365), layer=k.B_Cu)
    via(ports["U2.2"][0], (21.5, 19.365))
    route("U2.2", (21.5, 19.365))
    route("J3.1", (19, 29), "R2.1")
    route("U2.3", (22.0, 20.635), (21, 21.635), (21, 27), "R2.2", "C2.1")

    # ISP and reset.
    route("R1.2", (25, 18.0075), "U2.1", (26.7, 18.095))
    via(ports["U2.1"][0], (26.7, 18.095))
    route("J2.5", (31.145, 22.54), (26.7, 18.095), layer=k.B_Cu)
    route("U2.6", (37.5, 20.635), (40.675, 17.46), "J2.1")
    route("U2.5", (39.8, 21.905), (40.435, 21.27), (45.77, 21.27), "J2.4", w=0.24)
    route("U2.7", (35.4, 19.365), (36, 18.765), (36, 17.7), (38, 15.7), "R4.2")
    via(ports["U2.7"][0], (36, 17.7))
    route("J2.3", (38.3, 20), (36, 17.7), layer=k.B_Cu)
    route("R4.1", (36, 10.2))
    via(ports["R4.1"][0], (36, 10.2))
    route("J4.1", (36, 10.2), layer=k.B_Cu)

    # Bond both ground pours around the perimeter, near the bypass capacitors and the MCU.
    for p in [
        (2, 8),
        (2, 16),
        (2, 31),
        (14, 3),
        (14, 37),
        (27, 3),
        (27, 37),
        (41, 3),
        (41, 37),
        (54, 8),
        (54, 16),
        (54, 24),
        (54, 32),
        (10.85, 16.2),
        (34.1625, 16.45),
        (24.9125, 23.25),
        (27.6, 28),
        (28.8, 9.95),
        (10, 31),
        (40, 26),
        (14, 27),
        (39.55, 14.7),
    ]:
        via("GND", p, 0.7, 0.35)

    for layer in [k.F_Cu, k.B_Cu]:
        zone = k.ZONE(board)
        zone.SetLayer(layer)
        zone.SetNet(info["GND"])
        zone.SetPadConnection(k.ZONE_CONNECTION_FULL)
        zone.SetLocalClearance(mm(0.3))
        zone.SetMinThickness(mm(0.25))
        poly = zone.Outline()
        poly.NewOutline()
        for p in [(0, 0), (56, 0), (56, 40), (0, 40)]:
            poly.Append(pt(*p))
        board.Add(zone)

    board.BuildListOfNets()
    if not k.SaveBoard(str(output), board):
        raise OSError(f"Could not write {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schematic", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--footprints",
        type=Path,
        default=Path(os.getenv("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")),
    )
    parser.add_argument("--cli", default="kicad-cli")
    args = parser.parse_args()
    if not args.footprints.is_dir():
        parser.error(
            "Set --footprints to the directory containing the official KiCad 10 .pretty libraries"
        )
    with TemporaryDirectory() as td:
        folder = Path(td)
        sch = folder / "mini_encabulator.kicad_sch"
        board = sch.with_suffix(".kicad_pcb")
        netlist = sch.with_suffix(".xml")
        report = folder / "drc.json"
        shutil.copyfile(args.schematic, sch)
        subprocess.run(
            [
                args.cli,
                "sch",
                "export",
                "netlist",
                "--format",
                "kicadxml",
                "-o",
                netlist,
                sch,
            ],
            check=True,
        )
        build(netlist, args.footprints, board)
        # Fill and persist copper in the CLI: pcbnew.ZONE_FILLER crashes on Windows 10.0.0.
        subprocess.run(
            [
                args.cli,
                "pcb",
                "drc",
                "--format",
                "json",
                "--severity-all",
                "--severity-exclusions",
                "--schematic-parity",
                "--refill-zones",
                "--save-board",
                "-o",
                report,
                board,
            ],
            check=True,
        )
        results = json.loads(report.read_text(encoding="utf-8"))
        problems = (
            results["violations"]
            + results["unconnected_items"]
            + results["schematic_parity"]
        )
        if problems:
            raise SystemExit(json.dumps(problems, indent=2))
        args.output_dir.mkdir(parents=True, exist_ok=True)
        dest = args.output_dir / board.name
        shutil.copyfile(board, dest)
        print(dest)


if __name__ == "__main__":
    main()
