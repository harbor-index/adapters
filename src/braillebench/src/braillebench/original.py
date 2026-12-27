"""Run the same single-image prompt against the original dataset without Harbor."""

import argparse
import json
from pathlib import Path

from braillebench.adapter import PIN, read, rows
from braillebench.vision import MODEL, transcribe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", required=True, type=Path)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument(
        "--execute", action="store_true", help="Authorize 44 billable requests"
    )
    args = parser.parse_args()
    items = rows(args.upstream_dir)
    if not args.execute:
        print(f"Dry run: {len(items)} images, {MODEL}; no API calls")
        return
    args.run_dir.mkdir(parents=True, exist_ok=False)
    scores = {}
    for name, row in items.items():
        image = read(
            args.upstream_dir, row["image_path"], PIN["images"][str(row["id"])]
        )
        prediction = transcribe(image, args.run_dir / name)
        scores[name] = int(prediction == row["ground_truth"])
        (args.run_dir / "scores.json").write_text(json.dumps(scores, indent=2))
    print(f"EM: {sum(scores.values())}/{len(scores)}")


if __name__ == "__main__":
    main()
