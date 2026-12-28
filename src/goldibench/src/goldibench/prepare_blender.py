"""Run with the pinned Blender binary to pack task scenes for portable use.

blender -b --factory-startup -P prepare_blender.py -- DATA_DIR OUTPUT_DIR
Only source scenes and their image dependencies are read; no target programs are
applied. The resulting scenes retain the original geometry and render settings.
"""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def path_value(owner, key, value):
    # Blender fixed-width strings can retain old bytes after the NUL terminator.
    # Overwrite the whole path buffer before assigning the portable value.
    setattr(owner, key, "/" + "_" * 1022)
    setattr(owner, key, value)


def main():
    data, output = map(Path, sys.argv[sys.argv.index("--") + 1:])
    output.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(line) for line in (data / "bench_b1_blender/tasks.jsonl").read_text().splitlines()]
    sources = sorted({row["source_path"] for row in rows})
    records = {}
    for relative in sources:
        source = data / relative
        target = output / source.name
        bpy.ops.wm.open_mainfile(filepath=str(source))
        images = []
        for item in bpy.data.images:
            if item.source != "FILE":
                continue
            original = Path(bpy.path.abspath(item.filepath))
            if not item.packed_file:
                if not original.is_file():
                    raise FileNotFoundError(f"Unresolved scene dependency: {original.name}")
                item.pack()
            path_value(item, "filepath", "//" + original.name)
            for packed in item.packed_files:
                path_value(packed, "filepath", "//" + original.name)
            images.append(original.name)
        for scene in bpy.data.scenes:
            path_value(scene.render, "filepath", "//render")
        for screen in bpy.data.screens:
            for area in screen.areas:
                for space in area.spaces:
                    if space.type == "FILE_BROWSER" and space.params:
                        space.params.directory = b"/" + b"_" * 1022
                        space.params.directory = b"/tmp/"
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(target), check_existing=False,
                                  relative_remap=False, compress=False)
        records[relative] = {"file": target.name, "original_sha256": digest(source),
                             "portable_sha256": digest(target), "packed_images": images}
        print(f"Packed {source.name}: {len(images)} images", flush=True)
    (output / "manifest.json").write_text(json.dumps({"blender_version": bpy.app.version_string,
                                                     "scenes": records}, indent=2) + "\n")


if __name__ == "__main__":
    main()
