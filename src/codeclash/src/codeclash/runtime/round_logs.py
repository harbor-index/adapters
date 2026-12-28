"""Receive native round logs as data before passing them to a host-side scorer."""

from pathlib import Path
import shlex
import shutil
import tarfile
import tempfile

from .submissions import _container_id, _checked, copy_archive_to


VERSION = "regular-round-logs-v1"
# The recorder-heavy arenas produce large uncompressed traces. Keep these on
# disk and enforce limits before writing a partially received round to its path.
MAX_ARCHIVE_BYTES = 8 * 1024**3
MAX_ENTRIES = 250_000


def unpack_logs(stream, root):
    """Copy regular files into a fresh private directory. Ignore archive ownership and modes."""
    seen = set()
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        for member in archive:
            name = member.name.removeprefix("./")
            if member.isdir() and name in ("", "."):
                continue
            parts = name.split("/")
            if (
                any(part in ("", ".", "..") for part in parts)
                or "\\" in name
                or name in seen
                or len(parts) > 64
                or len(seen) >= MAX_ENTRIES
            ):
                raise ValueError("Invalid or duplicate native round log path")
            seen.add(name)
            destination = root.joinpath(*parts)
            if member.isdir():
                destination.mkdir(parents=True, exist_ok=True)
            elif (
                member.isreg()
                and not member.issparse()
                and 0 <= member.size <= MAX_ARCHIVE_BYTES
            ):
                destination.parent.mkdir(parents=True, exist_ok=True)
                with (
                    archive.extractfile(member) as source,
                    destination.open("xb") as output,
                ):
                    shutil.copyfileobj(source, output, length=1024 * 1024)
                    if output.tell() != member.size:
                        raise ValueError("Incomplete native round log")
            else:
                raise ValueError(
                    "Native round logs must be directories or regular files"
                )


def copy_round_logs(arena, round_num):
    destination = Path(arena.log_round(round_num))
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink() or (
        destination.exists() and any(destination.iterdir())
    ):
        raise ValueError("Native round log destination must be new or empty")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        staged = Path(temporary) / "files"
        staged.mkdir()
        with tempfile.TemporaryFile(dir=temporary) as stream:
            copy_archive_to(
                _container_id(arena.environment),
                f"{arena.log_env}/.",
                stream,
                MAX_ARCHIVE_BYTES,
                600,
            )
            stream.seek(0)
            unpack_logs(stream, staged)
        staged.replace(destination)
    _checked(arena.environment, f"rm -rf -- {shlex.quote(str(arena.log_env))}")
