"""Build both Harbor dataset manifests from the same Linux task tree."""

import tomllib
from pathlib import Path
from shutil import copytree

from harbor.models.dataset.manifest import DatasetManifest
from harbor.publisher.packager import Packager


def build(directory):
    tasks = sorted(directory.glob("eh-*"))
    count = len(tasks)
    lines = [
        "[dataset]",
        'name = "railbound/railbound"',
        (
            'description = "Railbound-Bench Hard200, first-attempt visual planning. '
            f'{count} puzzles. Paired S@1: GPT-5.4 Mini (3 runs) and GPT-5.4 (2 runs) each solved 0/20 per run on both arms. Adapter by Xiao Cui. Upstream: Li et al., arXiv:2611.28726."'
        ),
        'keywords = ["planning", "multimodal"]',
    ]
    for author in ["Siyuan Li", "Ethan Lin", "Xiang Li", "Tianming Liu"]:
        lines.extend(["[[dataset.authors]]", f'name = "{author}"'])
    for task in tasks:
        sha, _ = Packager.compute_content_hash(task)
        lines.extend(
            ["[[tasks]]", f'name = "railbound/{task.name}"', f'digest = "sha256:{sha}"']
        )
    data = "\n".join(lines) + "\n"
    if len(DatasetManifest.model_validate(tomllib.loads(data)).tasks) != count:
        raise ValueError("Incorrect manifest size")
    (directory / "dataset.toml").write_text(data)


def main():
    full = Path("datasets/railbound")
    subset = Path("datasets/railbound-parity")
    if len(list(full.glob("eh-*"))) != 200:
        raise ValueError("Expected 200 tasks")
    for i in range(1, 201, 10):
        slug = f"eh-{i:04d}"
        copytree(full / slug, subset / slug)
    build(full)
    build(subset)


if __name__ == "__main__":
    main()
