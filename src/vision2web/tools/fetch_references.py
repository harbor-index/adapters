"""Materialize pinned public website submissions without executing them or importing scores."""

import argparse
import hashlib
import json
import re
import tempfile
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

DATA = Path(__file__).resolve().parents[1] / "src/vision2web/data"
REVISION = "dd464e60b02f836e768fd9d21baa49c97a53edf6"
REPO = "zai-org/Vision2Web-Leaderboard"
TREE = f"https://huggingface.co/api/datasets/{REPO}/tree/{REVISION}/"
BLOBS = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/"
# Fixed by level, before scoring. The first L3 Opus example lacked its seed data.
SUBMISSIONS = {
    "webpage": "ClaudeCode+Claude-Opus-5",
    "frontend": "ClaudeCode+Claude-Opus-5",
    "website": "Codex+GPT-5.6-Sol",
}
# Use one complete public implementation per site. The startup checks exposed
# missing files, client crashes and platform-specific dependencies.
# See validation/paired-runs.md for the selection rule and capture coverage.
REPLACEMENTS = {
    "frontend/about_gitlab": "Codex+GPT-5.6-Sol",
    "frontend/afl": "Codex+GPT-5.6-Sol",
    "frontend/caplugs": "Codex+GPT-5.6-Sol",
    "frontend/casefox": "Codex+GPT-5.6-Sol",
    "frontend/community_hpe": "Codex+GPT-5.6-Sol",
    "frontend/cpr": "ClaudeCode+Claude-Opus-4.8",
    "frontend/fsb": "ClaudeCode+Claude-Opus-4.8",
    "frontend/gourmania": "ClaudeCode+Claude-Opus-4.8",
    "frontend/teacherserver": "Codex+GPT-5.6-Sol",
    "webpage/aihw": "Codex+GPT-5.6-Sol",
    "webpage/alberta_alis": "ClaudeCode+GLM-5.3-Flash",
    "webpage/ani": "Codex+GPT-5.6-Sol",
    "webpage/clickatell": "ClaudeCode+GLM-5.3-Flash",
    "webpage/cloudera": "ClaudeCode+Claude-Opus-4.8",
    "webpage/cms": "Codex+GPT-5.6-Sol",
    "webpage/dermstore": "Codex+GPT-5.6-Sol",
    "webpage/golfonline": "ClaudeCode+Claude-Opus-4.8",
    "webpage/hachette": "Codex+GPT-5.6-Sol",
    "webpage/hcss": "ClaudeCode+GLM-5.3-Flash",
    "webpage/monash": "Codex+GPT-5.6-Sol",
    "webpage/nxp": "Codex+GPT-5.6-Sol",
    "webpage/saskatoon": "Codex+GPT-5.6-Sol",
    "webpage/statista": "Codex+GPT-5.6-Sol",
    "webpage/weill-cornell-medicine": "Codex+GPT-5.6-Sol",
    "webpage/wikipedia": "ClaudeCode+GLM-5.3-Flash",
    "webpage/windpower_monthly": "Codex+GPT-5.6-Sol",
    "webpage/zoom": "Codex+GPT-5.6-Sol",
    "website/agendrix": "ClaudeCode+Claude-Opus-4.8",
    "website/bettys": "ClaudeCode+Claude-Opus-4.8",
    "website/biblio": "ClaudeCode+Claude-Opus-4.8",
    "website/brandeis": "ClaudeCode+Claude-Opus-4.8",
    "website/enzazaden": "ClaudeCode+Claude-Opus-4.8",
    "website/frauzinnie": "ClaudeCode+Claude-Opus-4.8",
    "website/gallup": "ClaudeCode+Claude-Opus-4.8",
    "website/invoicera": "ClaudeCode+Claude-Opus-4.8",
    "website/learnvern": "ClaudeCode+Claude-Opus-4.8",
    "website/luxurycleaning": "ClaudeCode+Claude-Opus-4.8",
    "website/marketingprofs": "ClaudeCode+Claude-Opus-4.8",
    "website/minneapolismn": "ClaudeCode+Claude-Opus-4.8",
    "website/permanent": "ClaudeCode+Claude-Opus-4.8",
    "website/scenario": "ClaudeCode+Claude-Opus-4.8",
    "website/stjohnsschool": "ClaudeCode+Claude-Opus-4.8",
    "website/storytel": "ClaudeCode+Claude-Opus-4.8",
    "website/trailrunnerstore": "ClaudeCode+Claude-Opus-4.8",
}
EXCLUDE = {
    "results",
    "test_results",
    "logs",
    ".playwright-cli",
    "node_modules",
    ".git",
    ".npmrc",
    "evaluation_result.json",
    "workflow.json",
}


def list_files(prefix):
    url = TREE + urllib.parse.quote(prefix) + "?recursive=true&limit=1000"
    seen = set()
    while url:
        if url in seen or not url.startswith(TREE):
            raise ValueError("Unexpected pagination for pinned leaderboard tree")
        seen.add(url)
        with urllib.request.urlopen(url, timeout=60) as response:
            link = response.headers.get("Link")
            page = json.load(response)
        yield from page
        url = None
        if link:
            match = re.search(r'<([^>]+)>;\s*rel="next"', link)
            if not match:
                raise ValueError("Unknown tree pagination, refusing partial snapshot")
            url = match[1]


def select_files(prefix, entries, tasks):
    selected = {task: {} for task in tasks}
    for item in entries:
        if item["type"] != "file":
            continue
        path = PurePosixPath(item["path"])
        relative = path.relative_to(prefix)
        if ".." in relative.parts or len(relative.parts) < 2 or str(path) != item["path"]:
            raise ValueError(f"Invalid submission path: {path}")
        task = relative.parts[0]
        if task not in selected:
            continue
        name = PurePosixPath(*relative.parts[1:])
        if (
            EXCLUDE.intersection(name.parts)
            or name.name.startswith(".env")
            or name.suffix == ".pid"
        ):
            continue
        if str(name) in selected[task]:
            raise ValueError(f"Duplicate submission file: {path}")
        selected[task][str(name)] = item
    for task, files in selected.items():
        if "start.sh" not in files:
            raise ValueError(f"No startup script in {prefix}/{task}")
    return selected


def materialize(item, target, cache):
    """Verify Git blob IDs for source files and SHA-256 for LFS assets, including cache hits."""
    oid = item.get("lfs", item)["oid"]
    if not re.fullmatch(r"[0-9a-f]{64}" if "lfs" in item else r"[0-9a-f]{40}", oid):
        raise ValueError("Invalid blob identifier")
    size = item["size"]
    cached = cache / oid
    if cached.is_file():
        data = cached.read_bytes()
    else:
        url = BLOBS + urllib.parse.quote(item["path"])
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read(size + 1)
    digest = hashlib.sha256(data).hexdigest()
    git_id = hashlib.sha1(f"blob {size}\0".encode() + data).hexdigest()
    if len(data) != size or oid != (digest if "lfs" in item else git_id):
        raise ValueError(f"Blob differs from pinned source: {item['path']}")
    if not cached.exists():
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temp:
            temp.write(data)
        Path(temp.name).replace(cached)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        out.write(data)
    return digest


def candidate_sources(tasks):
    for level, primary in SUBMISSIONS.items():
        names = [t.split("/")[1] for t in tasks if t.startswith(level + "/")]
        defaults = [name for name in names if f"{level}/{name}" not in REPLACEMENTS]
        prefix = f"{primary}/{level}"
        selected = select_files(prefix, list_files(prefix), defaults) if defaults else {}
        for name in names:
            task = f"{level}/{name}"
            if task in REPLACEMENTS:
                submission = REPLACEMENTS[task]
                tree = list_files(f"{submission}/{task}")
                files = select_files(f"{submission}/{level}", tree, [name])[name]
                yield task, submission, files
            else:
                yield task, primary, selected[name]


def fetch(split, dest, cache):
    manifest = json.loads((DATA / "parity_subset.json").read_text())
    catalog = json.loads((DATA / "catalog.json").read_text())
    groups = {
        "full": [r["id"] for r in catalog["tasks"]],
        "references": manifest["reference_calibration_ids"],
        "pilot": manifest["pilot_ids"],
        "parity": [r["id"] for r in manifest["tasks"]],
        "historical-10": [r["id"] for r in manifest["tasks"]],
    }
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Choose a new candidate directory: {dest}")
    cache.mkdir(parents=True, exist_ok=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    receipts = []
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp, ThreadPoolExecutor(4) as pool:
        staged = Path(tmp) / "candidates"
        for task, submission, files in candidate_sources(groups[split]):
            jobs = {
                path: pool.submit(materialize, item, staged / task / path, cache)
                for path, item in sorted(files.items())
            }
            receipts.append(
                {
                    "task": task,
                    "submission": submission,
                    "dataset_revision": catalog["revision"],
                    "code_revision": REVISION,
                    "candidate_files": [
                        {"path": path, "sha256": job.result()} for path, job in jobs.items()
                    ],
                }
            )
        (staged / "candidate-sources.json").write_text(json.dumps(receipts, indent=2) + "\n")
        staged.rename(dest)
    print(f"Prepared {len(receipts)} candidates. No websites executed or graded.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=Path.home() / ".cache/vision2web-blobs")
    parser.add_argument(
        "--split",
        choices=("references", "pilot", "parity", "historical-10", "full"),
        default="references",
    )
    args = parser.parse_args()
    fetch(args.split, args.output_dir, args.cache_dir)
