"""Verify the published frozen-site calibration against the saved, private reference runs.

Pass --evidence-dir and --download-receipts (the directory containing the original
per-site manifests or the candidate-sources.json written by fetch_references.py).
The default compares against validation/reference-checks.json. --emit prints regenerated JSON.
No network, Docker, model credentials, or model calls are required.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import mean
from urllib.parse import quote

ADAPTER = Path(__file__).resolve().parents[1]
RUNS = (
    ("webpage/recipecloud", "n-ref1", "h-ref2", "webpage-recipecloud"),
    ("frontend/anomali", "n-anomali1", "h-anomali1", "frontend-anomali"),
    ("website/filmmovement", "n-ref-film1", "h-ref-film1", "website-filmmovement-codex"),
)
JUDGES = {"VISUAL_MODEL": "gemini-3.1-pro-preview", "FUNCTIONAL_MODEL": "claude-sonnet-4-6"}
IMAGE_ID = "sha256:4a2f717cacecae28d89559aa451f0ce0d90283014fdfa8926bdb33f644b5bb4f"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def only(root, pattern):
    paths = list(root.glob(pattern))
    require(len(paths) == 1, f"Expected one {pattern} under {root}, found {len(paths)}")
    return paths[0]


def image_comparison(left, right):
    from PIL import Image, ImageChops

    same_bytes = sha(left) == sha(right)
    with Image.open(left) as original, Image.open(right) as harbor:
        require(original.size == harbor.size, f"Image dimensions differ: {left.name}")
        width, height = original.size
        if same_bytes:
            bounds, changed = None, 0
        else:
            diff = ImageChops.difference(original.convert("RGB"), harbor.convert("RGB"))
            r, g, b = diff.split()
            maximum = ImageChops.lighter(r, ImageChops.lighter(g, b))
            bounds = maximum.getbbox()
            changed = sum(maximum.histogram()[1:])
    return {
        "identical_png": same_bytes,
        "size": [width, height],
        "changed_rgb_pixels": changed,
        "total_pixels": width * height,
        "difference_box": list(bounds) if bounds else None,
    }


def check_designs(provenance, native, trusted, names):
    """Bind the saved reference images to the same dataset pin as the coding runs."""
    task = provenance["task"]
    inventory = provenance["source_files"]
    pins = load(ADAPTER / "src/vision2web/data/input-sha256.json")
    digest = hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
    require(digest == pins.get(task), f"Unpinned design inventory: {task}")
    result = {}
    for name in names:
        path = f"prototypes/{name}.jpg"
        expected = inventory.get(path)
        require(
            expected and sha(native / path) == sha(trusted / path) == expected,
            f"Design differs: {task}/{name}",
        )
        result[name] = expected
    return result


def check_source(task_id, receipt, generated, native, harbor):
    source = load(generated / "provenance.json")
    files = {f["path"]: f["sha256"] for f in receipt["candidate_files"]}
    require(len(files) == len(receipt["candidate_files"]), "Duplicate candidate source path")
    require(
        receipt["task"] == source["task"] == task_id and files == source["reference_files"],
        f"Candidate provenance differs: {task_id}",
    )
    require(receipt["dataset_revision"] == source["dataset_revision"], "Dataset revision differs")
    for name, expected in files.items():
        require(not Path(name).is_absolute() and ".." not in Path(name).parts, "Unsafe source path")
        for root in (native, harbor, generated / "solution/reference"):
            require(sha(root / name) == expected, f"Reference file differs: {task_id}/{name}")
    canonical = json.dumps(
        files, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    submission, revision = receipt["submission"], receipt["code_revision"]
    return {
        "submission": submission,
        "revision": revision,
        "source_url": "https://huggingface.co/datasets/zai-org/Vision2Web-Leaderboard/tree/"
        + revision
        + "/"
        + quote(submission + "/" + task_id),
        "verified_files": len(files),
        "file_hash_map_sha256": hashlib.sha256(canonical).hexdigest(),
    }


def trial(evidence, name, task_id, workflows):
    root = evidence / "jobs" / name
    harbor = name.startswith("h-")
    metric = only(root, "*/verifier/metrics.json" if harbor else "metrics/*/*/metrics.json")
    workspace = None if harbor else only(root, "results/*/*/*/*/test_results").parent
    results = metric.parent / "evaluation/test_results" if harbor else workspace / "test_results"
    record = load(metric)
    require(
        record["id"] == task_id
        and record["judge_models"] == JUDGES
        and record["status"] == "graded"
        and record["success"] is True,
        f"Invalid trial {name}",
    )
    if not harbor:
        native = load(root / "run.json")
        require(
            native["mode"] == "frozen_candidate"
            and native["task_ids"] == [task_id]
            and native["memory_mb"] == 3072
            and native["cpus"] == 2,
            "Wrong native replay",
        )
        if name != "n-ref1":
            require(
                native["runtime_image_id"] == IMAGE_ID
                and native["website_user"] == "website (uid 1000)",
                "Wrong native replay environment",
            )
    expected = {key for w in workflows for key in w.get("prototype", {})}
    require(set(record["prototypes"]) == expected, f"Wrong prototype set: {name}")
    events = record["workflow_events"]
    require(len(events) == len(workflows), f"Incomplete workflows: {name}")
    cases, functions, prototypes, images = {}, {}, {}, {}
    for i, workflow in enumerate(workflows):
        event = events[i]
        keys = set(workflow.get("prototype", {}))
        require(
            event["workflow"] == i
            and set(event["scored"]) == set(event["captured"]) == keys
            and event.get("runner_exit", 0) == 0,
            f"Incomplete workflow: {name}/{i}",
        )
        for j, case in enumerate(workflow.get("content", [])):
            key = f"workflow_{i}:test_case_{j}"
            verdict = load(results / Path(*key.split(":")) / "result.json")["result"]
            require(verdict in ("Pass", "Fail", "Blocked"), f"Invalid verdict: {name}/{key}")
            cases[key] = verdict
            if case.get("validations"):
                functions[key] = int(verdict == "Pass")
    for key in sorted(expected):
        scores = load(results / "prototypes" / (key + "_scores.json"))
        values = [item["score"] for item in scores]
        require(
            values
            and all(type(v) in (int, float) and v in (0, 0.25, 0.5, 0.75, 1) for v in values),
            f"Invalid judge output: {name}/{key}",
        )
        prototypes[key] = mean(values)
        images[key] = sha(results / "prototypes" / (key + "_actual.png"))
    require(
        functions == record["function"] and prototypes == record["prototypes"],
        f"Scores disagree with verifier: {name}",
    )
    visual = mean(prototypes.values())
    functional = mean(functions.values()) if functions else None
    reward = visual if functional is None else (visual + functional) / 2
    if harbor:
        job = load(metric.parents[1] / "result.json")
        require(
            job.get("exception_info") is None
            and job["reward_valid"] is True
            and job["verifier_environment_mode"] == "separate"
            and job["agent_info"]["name"] == "oracle"
            and all(
                math.isclose(reward, n, rel_tol=0, abs_tol=1e-12)
                for n in (
                    float((metric.parent / "reward.txt").read_text()),
                    job["verifier_result"]["rewards"]["reward"],
                )
            ),
            f"Wrong Harbor reward: {name}",
        )
    audit = {
        "id": task_id,
        "vs": visual,
        "fs": functional,
        "reward": reward,
        "prototypes": len(prototypes),
        "cases": len(functions),
        "workflow_count": len(workflows),
        "images": images,
    }
    require(audit == load(evidence / "reference-audit.json")[name], f"Saved audit differs: {name}")
    return (
        {
            "run": name,
            "visual": visual,
            "functional": functional,
            "reward": reward,
            "prototype_scores": prototypes,
            "png_sha256": images,
        },
        cases,
        results,
        workspace,
    )


def report(evidence, receipts):
    cases_by_task = {}
    revisions = set()
    manifest = receipts / "candidate-sources.json"
    downloads = load(manifest) if manifest.is_file() else []
    sources = {item["task"]: item for item in downloads}
    require(len(sources) == len(downloads), "Repeated download receipt")
    for task_id, original, harbor, receipt_dir in RUNS:
        generated = evidence / "references" / ("vision2web-" + task_id.replace("/", "-"))
        provenance = load(generated / "provenance.json")
        revisions.add((provenance["upstream_revision"], provenance["dataset_revision"]))
        workflow_path = generated / "tests/data" / task_id / "workflow.json"
        require(
            sha(workflow_path) == provenance["source_files"]["workflow.json"], "Workflow changed"
        )
        workflows = load(workflow_path)
        n, nc, nr, native = trial(evidence, original, task_id, workflows)
        h, hc, hr, _ = trial(evidence, harbor, task_id, workflows)
        designs = check_designs(provenance, native, workflow_path.parent, n["png_sha256"])
        source = check_source(
            task_id,
            sources[task_id]
            if manifest.is_file()
            else load(receipts / receipt_dir / "provenance.json"),
            generated,
            native,
            only(evidence / "jobs" / harbor, "*/artifacts/website"),
        )
        images = {
            k: image_comparison(
                nr / "prototypes" / (k + "_actual.png"), hr / "prototypes" / (k + "_actual.png")
            )
            for k in n["png_sha256"]
        }
        cases = {}
        for i, wf in enumerate(workflows):
            for j, case in enumerate(wf.get("content", [])):
                key = f"workflow_{i}:test_case_{j}"
                cases[key] = {
                    "scored": bool(case.get("validations")),
                    "original": nc[key],
                    "harbor": hc[key],
                }
        scored = [c for c in cases.values() if c["scored"]]
        entry = {
            "case_counts": {
                "scored": len(scored),
                "setup_only": len(cases) - len(scored),
                "scored_verdicts_matching": sum(c["original"] == c["harbor"] for c in scored),
                "original_passed": sum(c["original"] == "Pass" for c in scored),
                "harbor_passed": sum(c["harbor"] == "Pass" for c in scored),
            },
            "source": source,
            "workflows": len(workflows),
            "original": n,
            "harbor": h,
            "case_verdicts": cases,
            "design_sha256": designs,
            "screenshots": images,
            "identical_png_pairs": sum(x["identical_png"] for x in images.values()),
            "identical_png_pairs_with_different_scores": sum(
                image["identical_png"] and n["prototype_scores"][key] != h["prototype_scores"][key]
                for key, image in images.items()
            ),
        }
        if task_id == "webpage/recipecloud":
            blank = trial(evidence, "h-blank1", task_id, workflows)[0]
            require(
                blank["reward"] == 0 and blank["png_sha256"] != h["png_sha256"],
                "Blank-page control did not separate from reference",
            )
            negative = evidence / "negative" / generated.name
            prescribed = load(negative / "provenance.json")["reference_files"]
            require(
                prescribed == {"start.sh": sha(negative / "solution/reference/start.sh")},
                "Unexpected blank-page control source",
            )
            blank["start_sh_sha256"] = prescribed["start.sh"]
            entry["harbor_blank_page"] = blank
            entry["deployment_note"] = (
                "This first native run used the original root deployment. Later native reference runs used website UID 1000."
            )
        if task_id == "website/filmmovement":
            entry["failed_checks"] = {
                "workflow_2:test_case_3": "Play the trailer on the film detail page.",
                "workflow_4:test_case_1": "Play the trailer on the DVD detail page.",
            }
            entry["source_note"] = (
                "The first candidate (ClaudeCode+Claude-Opus-5) lacked src/data and failed at database seeding. The scored pair uses the public Codex submission."
            )
        cases_by_task[task_id] = entry
    require(len(revisions) == 1, "Reference task revisions differ")
    upstream, dataset = revisions.pop()
    return {
        "scope": "Three frozen public website implementations replayed once per harness, plus one Harbor blank-page control. These trials assess reference behavior and do not measure coding-agent parity.",
        "date_pacific": "2026-12-12",
        "upstream_revision": upstream,
        "dataset_revision": dataset,
        "judges": JUDGES,
        "environment": {
            "arch": "linux/arm64",
            "cpus": 2,
            "memory_mb": 3072,
            "harbor": "0.28.0",
            "docker": "28.5.1",
            "runtime_image_id": IMAGE_ID,
        },
        "scores": "Visual is the mean of per-prototype component averages. Functional is the pass fraction of cases with validations. Reward is visual at L1 and the mean of visual and functional at L2/L3; all scores are on [0,1].",
        "screenshots": "PNG identity compares SHA-256 hashes. Pixel counts compare decoded RGB values. Difference boxes use left, top, right, bottom coordinates with exclusive upper bounds.",
        "provenance": "The source digest is SHA-256 over the UTF-8 compact, sorted-key JSON map from relative file paths to SHA-256. Original download receipts were checked against the staged sources, the native replay workspace and the website artifact collected from the Harbor trial.",
        "limitations": [
            "Public model-generated submissions are reference candidates. The benchmark does not certify them as gold solutions, and this evidence covers three of 193 tasks.",
            "One replay per side cannot estimate judge variance, establish architecture equivalence, or separate rendering differences from judge variation when screenshots differ.",
        ],
        "totals": {
            "paired_reference_sites": len(cases_by_task),
            "png_pairs": sum(len(t["screenshots"]) for t in cases_by_task.values()),
            "identical_png_pairs": sum(t["identical_png_pairs"] for t in cases_by_task.values()),
            "identical_png_pairs_with_different_scores": sum(
                t["identical_png_pairs_with_different_scores"] for t in cases_by_task.values()
            ),
            "scored_cases": sum(t["case_counts"]["scored"] for t in cases_by_task.values()),
            "matching_scored_verdicts": sum(
                t["case_counts"]["scored_verdicts_matching"] for t in cases_by_task.values()
            ),
        },
        "tasks": cases_by_task,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--download-receipts", type=Path, required=True)
    parser.add_argument("--emit", action="store_true")
    args = parser.parse_args()
    result = report(args.evidence_dir, args.download_receipts)
    if args.emit:
        print(json.dumps(result, indent=2, allow_nan=False))
    else:
        require(
            result == load(ADAPTER / "validation/reference-checks.json"),
            "Published reference record differs",
        )
        print("Verified three paired reference sites and one blank-page control.")


if __name__ == "__main__":
    main()
