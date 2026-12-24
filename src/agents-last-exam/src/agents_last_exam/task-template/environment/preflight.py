"""Confirm the desktop image is ready before using any agent budget."""

import shutil
from pathlib import Path

base = Path(__file__).parent
if not (base / "input").is_dir() or not (base / "software/OpenKiCad.bat").is_file():
    raise RuntimeError("The sandbox must stage environment/ at the task workdir")

locations = (
    Path(r"C:\Users\User\AppData\Local\Programs\KiCad\10.0\bin"),
    Path(r"C:\Softwares\KiCad\10.0\bin"),
    Path(r"C:\Program Files\KiCad\10.0\bin"),
)
for program in ("kicad.exe", "kicad-cli.exe"):
    if not (
        shutil.which(program) or any((path / program).is_file() for path in locations)
    ):
        raise RuntimeError(f"Missing {program} on the Windows desktop")
(base / "output").mkdir(exist_ok=True)
