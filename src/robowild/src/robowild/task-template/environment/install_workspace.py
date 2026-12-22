"""Install only the public workspace trees produced by LimitedWorkspace.provision."""

import os
from pathlib import Path
import tarfile

ROOT = Path("/workspace")


def unpack(source, root):
    with tarfile.open(source, "r:gz") as archive:
        for member in archive:
            name = Path(member.name)
            if (
                not name.parts
                or name.parts[0] not in {"sdk", "dependencies", "robot"}
                or ".." in name.parts
                or not (member.isdir() or member.isfile())
            ):
                raise ValueError(f"Unexpected workspace entry: {name}")
            archive.extract(member, root, filter="data")
            path = root / name
            path.chmod(0o755 if member.isdir() else 0o644)
    for required in (
        "sdk/pyproject.toml",
        "sdk/src/robot_sdk/client.py",
        "robot/description.json",
        "dependencies/curobo",
    ):
        if not (root / required).exists():
            raise FileNotFoundError(required)


if __name__ == "__main__":
    archive = Path("/opt/robowild/public.tar.gz")
    unpack(archive, ROOT)
    archive.unlink()
    for name in ("request.fifo", "response.fifo"):
        path = ROOT / ".harness" / name
        os.mkfifo(path)
        path.chmod(0o666)
