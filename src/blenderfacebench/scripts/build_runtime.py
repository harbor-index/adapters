"""Build reusable dependency-only images for hosts whose Compose builds are offline."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from blenderfacebench.adapter import RUNTIME_IMAGES, TEMPLATE


def build(dockerfile: str, tag: str, context: str, options: list[str]) -> None:
    subprocess.run(
        ["podman", "build", "--layers", *options, "-f", "-", "-t", tag, context],
        input=dockerfile,
        text=True,
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--codex",
        action="store_true",
        help="Also build the pinned Codex agent image required by --split parity",
    )
    parser.add_argument(
        "--blender-cache",
        type=Path,
        help="Trusted upstream cache containing the verified blender-5.2.1-linux-x64 directory",
    )
    args = parser.parse_args()
    base = (TEMPLATE / "environment/Dockerfile").read_text().split("COPY runtime/")[0]
    packages = (
        (TEMPLATE / "tests/Dockerfile").read_text().split("COPY blenderfacebench/")[0]
    )
    options = []
    if args.blender_cache:
        cache = args.blender_cache.resolve()
        if not (cache / "blender-5.2.1-linux-x64/blender").is_file():
            parser.error("Expected Blender 5.2.1 under --blender-cache")
        options = ["--build-context", f"release={cache}"]
        base = (
            base.split("ARG BLENDER=")[0]
            + """\
COPY --from=release blender-5.2.1-linux-x64 /opt/blender/blender-5.2.1-linux-x64
RUN ln -s /opt/blender/blender-5.2.1-linux-x64/blender /usr/local/bin/blender \\
    && blender --background --factory-startup --python-exit-code 1 \\
        --python-expr "import bpy, numpy; assert bpy.app.version == (5, 2, 1)"
"""
        )
    # No build context contains a specific task or a solution.
    with tempfile.TemporaryDirectory() as ctx:
        build(base, RUNTIME_IMAGES["agent"], ctx, options)
        build(
            f"FROM {RUNTIME_IMAGES['agent']}\n{packages}",
            RUNTIME_IMAGES["verifier"],
            ctx,
            [],
        )
        if args.codex:
            codex = (TEMPLATE / "environment/codex.Dockerfile").read_text()
            build(
                f"FROM {RUNTIME_IMAGES['agent']}\n{codex}",
                RUNTIME_IMAGES["codex"],
                ctx,
                [],
            )


if __name__ == "__main__":
    main()
