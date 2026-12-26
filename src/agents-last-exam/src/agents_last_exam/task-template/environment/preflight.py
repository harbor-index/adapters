"""Locate a KiCad 10 installation compatible with the upstream Windows launcher."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent


def kicad_bin() -> Path:
    local = Path(os.environ["LOCALAPPDATA"]) / "Programs/KiCad/10.0/bin"
    candidates = [local]
    # Navswitch's upstream launcher only knows the per-user KiCad 10 path.
    if not (BASE / "input/project").is_dir():
        candidates.extend(
            [
                Path("C:/Softwares/KiCad/10.0/bin"),
                Path("C:/Program Files/KiCad/10.0/bin"),
            ]
        )
        if exe := shutil.which("kicad-cli.exe"):
            candidates.append(Path(exe).parent)
    for folder in candidates:
        if all((folder / name).is_file() for name in ("kicad.exe", "kicad-cli.exe")):
            return folder
    raise RuntimeError(f"Missing KiCad 10 desktop and CLI; checked {candidates}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-pcbnew", type=Path)
    args = parser.parse_args()
    if not (BASE / "input").is_dir() or not (BASE / "software/OpenKiCad.bat").is_file():
        raise RuntimeError("The sandbox must stage environment/ at the task workdir")
    tools = kicad_bin()
    output = BASE / "output"
    output.mkdir(exist_ok=True)
    if args.run_pcbnew:
        # pcbnew is a native extension: use KiCad's own Python, not the CUA interpreter.
        subprocess.run(
            [
                tools / "python.exe",
                args.run_pcbnew,
                "--cli",
                tools / "kicad-cli.exe",
                "--footprints",
                tools.parent / "share/kicad/footprints",
                "--schematic",
                BASE / "input/mini_encabulator.kicad_sch",
                "--output-dir",
                output,
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
