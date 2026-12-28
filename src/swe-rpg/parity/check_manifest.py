import sys
from pathlib import Path
from harbor.cli.add import _resolve_local_task
from harbor.models.dataset.manifest import DatasetManifest


def verify(directory):
    manifest = DatasetManifest.from_toml_file(directory / "dataset.toml")
    expected = {task.name: task.digest for task in manifest.tasks}
    if len(expected) != len(manifest.tasks) or len(expected) != 163:
        raise ValueError("Expected 163 distinct task references")
    actual = {}
    for config in directory.glob("*/task.toml"):
        ref = _resolve_local_task(config.parent)
        if ref.name in actual:
            raise ValueError(f"Duplicate task {ref.name}")
        actual[ref.name] = ref.digest
    if actual != expected:
        raise ValueError("Generated packages differ from the dataset manifest")
    print("Verified all 163 SWE-RPG package digests.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
