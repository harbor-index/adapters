"""Fetch the revisions in the frozen Mathlib project, without full git histories."""

import json
import subprocess
from pathlib import Path

for dep in json.loads(Path("lake-manifest.json").read_text())["packages"]:
    dest = Path(".lake/packages") / dep["name"]
    dest.mkdir(parents=True)

    def git(*args, dest=dest):
        subprocess.run(["git", "-C", dest, *args], check=True)

    git("init", "-q")
    git("remote", "add", "origin", dep["url"])
    git("fetch", "--depth=1", "origin", dep["rev"])
    git("checkout", "-q", "--detach", dep["rev"])
    if dep["name"] == "proofwidgets":
        git("fetch", "--depth=1", "origin", "tag", "v0.0.84")
    subprocess.run(
        ["git", "config", "--system", "--add", "safe.directory", str(dest.resolve())],
        check=True,
    )
