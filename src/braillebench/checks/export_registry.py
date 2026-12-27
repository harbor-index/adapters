"""Export the 44 registry tasks without mirroring any upstream photos or labels."""

import argparse
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from braillebench.adapter import PIN, URL, BraillebenchAdapter, rows


def export(output, source):
    items = rows(source)
    output.mkdir(parents=True, exist_ok=False)
    manifest = [
        "[dataset]",
        'name = "braillebench/braillebench"',
        (
            'description = "Transcribe 44 real Grade-2 Braille photographs. '
            "Strict exact match; GPT-5.4 direct and Harbor means 2.27% and 1.14%. "
            'Adapted by Xiao Cui from BrailleBench by Jangra et al."'
        ),
        (
            'authors = ["Kartik Jangra", "Atharva Gawane", "Siddharth Pulipaka", '
            '"Hemachandran Karah", "Raj Dabre"]'
        ),
        'keywords = ["braille", "ocr", "multimodal"]',
    ]
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        if BraillebenchAdapter(root, source).run() != (44, 0):
            raise RuntimeError("Expected 44 fresh tasks")
        for name, row in items.items():
            task = output / name
            shutil.copytree(
                root / name,
                task,
                ignore=shutil.ignore_patterns(
                    "target.txt", "oracle.txt", "image.png", "__pycache__"
                ),
            )
            manifest.extend(["", "[[tasks]]", f'name = "braillebench/{name}"'])
            image = task / "environment/Dockerfile"
            digest = PIN["images"][str(row["id"])]
            image.write_text(
                image.read_text().replace(
                    "COPY image.png /workspace/image.png",
                    f"ADD --checksum=sha256:{digest} --chmod=0444 {URL}{row['image_path']} /workspace/image.png",
                ),
                newline="\n",
            )
            tests = task / "tests/Dockerfile"
            base = tests.read_text().splitlines()[0]
            tests.write_text(
                f"{base} AS data\n"
                f"ADD --checksum=sha256:{PIN['labels_sha256']} {URL}labels.jsonl /labels.jsonl\n"
                'RUN python3 -I -c "import json,pathlib; '
                "rows=map(json.loads,open('/labels.jsonl',encoding='utf8')); "
                f"target,=[r['ground_truth'] for r in rows if str(r['id'])=='{row['id']}' and r['grade']==2]; "
                "pathlib.Path('/target.txt').write_bytes(target.encode())\"\n"
                f"{base}\nCOPY . /tests\nCOPY --from=data /target.txt /tests/target.txt\n",
                newline="\n",
            )
    (output / "dataset.toml").write_text("\n".join(manifest) + "\n", newline="\n")
    (output / "prepare_oracle.py").write_text(
        '"""Materialize local oracle files before running the optional reference agent."""\n'
        "import hashlib, json\nfrom pathlib import Path\nfrom urllib.request import urlopen\n\n"
        f'with urlopen("{URL}labels.jsonl", timeout=60) as response:\n'
        "    raw = response.read()\n"
        f'if hashlib.sha256(raw).hexdigest() != "{PIN["labels_sha256"]}":\n'
        '    raise ValueError("Unexpected labels digest")\n'
        "root = Path(__file__).resolve().parent\n"
        "for row in map(json.loads, raw.splitlines()):\n"
        '    if row["grade"] == 2:\n'
        '        key = root / f"grade-2-{row[\'id\']}" / "solution/oracle.txt"\n'
        '        key.write_bytes(row["ground_truth"].encode())\n',
        newline="\n",
    )
    (output / ".gitignore").write_bytes(b"*/solution/oracle.txt\n")
    (output / "README.md").write_text(
        "# BrailleBench Grade-2\n\n"
        "44 tasks, one contracted Braille photograph each. The agent receives the photo only. "
        "Docker BuildKit fetches SHA-256 pinned inputs from the [upstream repository]"
        f"(https://github.com/Kartik0806/BrailleBench/tree/{PIN['commit']}). "
        "Only the separate verifier builds with labels. Agent and verifier need no network at runtime.\n\n"
        "Run from this directory on Linux with Harbor 0.29.0 and Docker Compose. "
        "The optional oracle needs a one-time host step; ordinary agents do not.\n\n"
        + "```bash\npython3 prepare_oracle.py\n"
        'harbor run -p "$PWD" -a oracle -e docker --jobs-dir "$PWD/../jobs" -n 4\n'
        + "```\n\n[Adapter, scoring and run records](https://github.com/harbor-index/adapters/pull/157)\n",
        newline="\n",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--upstream-dir", type=Path)
    args = parser.parse_args()
    export(args.output, args.upstream_dir)
