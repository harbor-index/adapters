"""Build-time download of official @openai/codex@0.118.0 and its ripgrep."""
import base64
import hashlib
import platform
import shutil
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

PACKAGES = {
    "x86_64": ("x64", "vzU2d/gwAmZbf/DnwVzfQiNN3Ri04XpaZiJkHElIvGoqFbdrxRQFYTtslGDISYIO3o+POADZcFZIfamFsZj9yQ=="),
    "aarch64": ("arm64", "YKWmIqLBu9mmBhN3JHQNkLzk0BtAtV6LBPvhnL5eeHkNrChvA6PKrhsjy0O7wvRkiByZY/1dD14qVdAUfxcbiA=="),
}


if __name__ == "__main__":
    arch = platform.machine()
    package, digest = PACKAGES[arch]
    url = f"https://registry.npmjs.org/@openai/codex/-/codex-0.118.0-linux-{package}.tgz"
    with tempfile.TemporaryFile() as tmp:
        with urlopen(url, timeout=90) as response:
            shutil.copyfileobj(response, tmp)
        tmp.seek(0)
        if hashlib.file_digest(tmp, "sha512").digest() != base64.b64decode(digest):
            raise RuntimeError("Unexpected Codex package digest")
        tmp.seek(0)
        with tarfile.open(fileobj=tmp, mode="r:gz") as archive:
            for relative in ("codex/codex", "path/rg"):
                target = Path("/usr/local/bin") / Path(relative).name
                name = f"package/vendor/{arch}-unknown-linux-musl/{relative}"
                with archive.extractfile(name) as source, target.open("wb") as dest:
                    shutil.copyfileobj(source, dest)
                target.chmod(0o755)
