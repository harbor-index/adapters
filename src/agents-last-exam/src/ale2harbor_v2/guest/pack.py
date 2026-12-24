"""Pack a directory on the VM into one archive, so it crosses the network as a
single checked file instead of one round trip per file.

    python pack.py --source <dir> --archive <out.tar.gz> --report <out.json> [--vss]

Runs inside the VM with the image's Python. With --vss, retry locked files
from one Windows shadow copy after the normal pass. Files still unavailable
are listed in the report. Exit code 3: no such source.

The report: ``{"size", "sha256"}`` of the archive, how many ``files`` and
uncompressed ``bytes`` it holds, and ``skipped`` as ``[{"path", "error"}]``.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from contextlib import contextmanager

_BLOCK = 1 << 20


class _Hashing:
    """Write-only file that hashes and counts what passes through it."""

    def __init__(self, raw):
        self.raw, self.sha256, self.size = raw, hashlib.sha256(), 0

    def write(self, data):
        self.sha256.update(data)
        self.size += len(data)
        return self.raw.write(data)


class _Exactly:
    """Reads exactly ``size`` bytes for the tar member. A file that turns out
    shorter (truncated while being read) is padded with zeros, because a short
    member would corrupt every file packed after it."""

    def __init__(self, raw, size):
        self.raw, self.left, self.short = raw, size, False

    def read(self, n):
        n = min(n, self.left)
        try:
            data = self.raw.read(n) if n and not self.short else b""
        except OSError:
            data = b""
        if len(data) < n:
            self.short = True
            data += b"\0" * (n - len(data))
        self.left -= n
        return data


def _powershell(script, **env):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script],
        env={**os.environ, **env}, capture_output=True, text=True, errors="replace", timeout=90)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"PowerShell exit {result.returncode}")
    return result.stdout.strip()


@contextmanager
def _snapshot(source):
    drive, folder = os.path.splitdrive(source)
    try:
        shadow_id, device = _powershell(r"""
            $copy = ([wmiclass]'root\cimv2:Win32_ShadowCopy').Create($env:VSS_VOLUME, 'ClientAccessible')
            if ($copy.ReturnValue -ne 0) { throw "Win32_ShadowCopy.Create returned $($copy.ReturnValue)" }
            $copy.ShadowID
            (Get-WmiObject Win32_ShadowCopy -Filter "ID='$($copy.ShadowID)'").DeviceObject
        """, VSS_VOLUME=drive + "\\").splitlines()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"VSS create failed: {error}", file=sys.stderr)
        yield None
        return
    try:
        yield device + folder
    finally:
        try:
            _powershell("""(Get-WmiObject Win32_ShadowCopy -Filter "ID='$env:VSS_ID'").Delete()""", VSS_ID=shadow_id)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print(f"VSS cleanup failed ({shadow_id}): {error}", file=sys.stderr)


def pack(source, archive, report, *, vss=False):
    source = os.path.abspath(source)
    if not os.path.isdir(source):
        return 3
    walk_root = "\\\\?\\" + source if os.name == "nt" and not source.startswith("\\\\") else source  # long paths
    files = total = 0
    skipped = []
    locked = []
    with open(archive, "wb") as raw:
        out = _Hashing(raw)
        with tarfile.open(fileobj=out, mode="w|gz", compresslevel=1, format=tarfile.PAX_FORMAT) as tar:
            def add(path, arcname, *, retry=False):
                nonlocal files, total
                try:
                    with open(path, "rb") as handle:
                        info = tar.gettarinfo(arcname=arcname, fileobj=handle)
                        if not info.isreg():
                            return
                        body = _Exactly(handle, info.size)
                        tar.addfile(info, body)
                except OSError as error:
                    pending = locked if retry and isinstance(error, PermissionError) else skipped
                    pending.append({"path": arcname, "error": str(error)})
                    return
                if body.short:
                    skipped.append({"path": arcname, "error": "changed while being read; padded with zeros"})
                files += 1
                total += info.size

            for folder, _, names in os.walk(walk_root):
                inside = os.path.relpath(folder, walk_root).replace(os.sep, "/")
                if inside != ".":
                    tar.addfile(tar.gettarinfo(folder, arcname=inside))     # keeps empty directories
                for name in sorted(names):
                    path = os.path.join(folder, name)
                    arcname = name if inside == "." else inside + "/" + name
                    add(path, arcname, retry=vss)
            if locked:
                with _snapshot(source) as snapshot:
                    if snapshot is None:
                        skipped.extend(locked)
                    else:
                        for item in locked:
                            add(os.path.join(snapshot, *item["path"].split("/")), item["path"])
    with open(report, "w", encoding="utf-8") as handle:
        json.dump({"size": out.size, "sha256": out.sha256.hexdigest(), "files": files, "bytes": total,
                   "skipped": skipped}, handle)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for option in ("--source", "--archive", "--report"):
        parser.add_argument(option, required=True)
    parser.add_argument("--vss", action="store_true")
    args = parser.parse_args()
    sys.exit(pack(args.source, args.archive, args.report, vss=args.vss))
