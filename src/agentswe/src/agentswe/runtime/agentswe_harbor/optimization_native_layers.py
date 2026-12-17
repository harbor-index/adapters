from __future__ import annotations

import json
import os
import shutil
import sys
import tarfile
from pathlib import Path

# A `docker save` archive's layers after the first <skip> applied onto this root, as `docker load` stacks them: a
# .wh.<name> entry removes <name>, a .wh..wh..opq entry empties its directory first. Image builds run it on the
# archive's base image (optimization_tbench.py).
WHITEOUT, OPAQUE = ".wh.", ".wh..wh..opq"


def remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.is_symlink() or path.exists():
        path.unlink()


def apply(layer: tarfile.TarFile, root: Path) -> None:
    members = layer.getmembers()
    for member in members:
        path = root / member.name
        if path.name == OPAQUE:
            for child in path.parent.iterdir() if path.parent.is_dir() else ():
                remove(child)
        elif path.name.startswith(WHITEOUT):
            remove(path.with_name(path.name.removeprefix(WHITEOUT)))
    for member in members:
        if not Path(member.name).name.startswith(WHITEOUT):
            if (root / member.name).is_symlink() or ((root / member.name).exists() and not member.isdir()):
                remove(root / member.name)
            layer.extract(member, root, numeric_owner=True, filter="fully_trusted")


def main() -> None:
    archive, skip = Path(sys.argv[1]), int(sys.argv[2])
    with tarfile.open(archive) as image:
        manifest = json.load(image.extractfile("manifest.json"))[0]
        for name in manifest["Layers"][skip:]:
            with tarfile.open(fileobj=image.extractfile(name)) as layer:
                apply(layer, Path(os.sep))


if __name__ == "__main__":
    main()
