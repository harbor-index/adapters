"""The original-side parity runner.

evaluate.py reads `<benchmark_test_path>/<data_file>` as a JSON list of questions and the images
from `<benchmark_test_path>/<Category>/<Task>/<Level>/<Image_id>.png`. The Hugging Face release
ships a parquet file and images.zip instead, so `prepare` writes them out in that layout. The run
itself is the original command line, unchanged; `score` then runs the original get_answer on the
results file it wrote.

    uv run python3 -m spatialviz_bench.original prepare --benchmark-dir DIR [--task-ids ...]
    uv run python3 <checkout>/evaluation/evaluate.py --model_list openai/gpt-4o-2024-08-06 \
        --benchmark_test_path DIR --data_file SpatialViz_Bench_test.json --save_dir RESULTS \
        --run_mode modify --openrouter_api_key "$OPENROUTER_API_KEY"
    uv run python3 -m spatialviz_bench.original score --results RESULTS/results_gpt-4o-2024-08-06.jsonl

Use a new, empty RESULTS directory for every run, and run the command once. In an empty directory
`--run_mode modify` runs a fresh evaluation and writes results_<model>.jsonl. Running it again in
the same directory is not a retry of failed calls only: it asks again for every record without a
valid A-D answer (has_valid_answer), including replies that were scored wrong for having none, and
writes results_<model>_modify.jsonl. The Harbor side asks once per task, so the original side does
too, and failed calls ("Failed!!!") are left out and counted on both sides.
"""

import argparse
import json
from pathlib import Path

from spatialviz_bench import source
from spatialviz_bench.adapter import task_id

DATA_FILE = "SpatialViz_Bench_test.json"
TAIL_FALLBACK = False


def prepare(benchmark_dir: Path, task_ids: list[str] | None) -> int:
    questions = source.load_questions()
    if task_ids:
        missing = sorted(set(task_ids) - {task_id(question.record) for question in questions})
        if missing:
            raise ValueError(f"Unknown task ids: {', '.join(missing)}")
        questions = [question for question in questions if task_id(question.record) in task_ids]
    benchmark_dir.mkdir(parents=True, exist_ok=True)
    for question in questions:
        image_file = benchmark_dir / source.image_path(question.record)
        image_file.parent.mkdir(parents=True, exist_ok=True)
        image_file.write_bytes(question.image_png)
    records = [question.record for question in questions]
    (benchmark_dir / DATA_FILE).write_text(json.dumps(records, ensure_ascii=False, indent=4), encoding="utf-8")
    return len(records)


def score(results_file: Path) -> dict:
    """The original get_answer's counting for a results file, written next to it."""
    evaluate = source.load_evaluate()
    evaluate.get_answer(str(results_file), str(results_file.parent), tail_fallback=TAIL_FALLBACK)
    counting_file = results_file.parent / f"{results_file.name[: -len('.jsonl')]}_counting.json"
    return json.loads(counting_file.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Original-side SpatialViz-Bench parity runner.")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare", help="Write the release in the layout evaluate.py reads.")
    prepare_parser.add_argument("--benchmark-dir", type=Path, required=True)
    prepare_parser.add_argument("--task-ids", nargs="+", default=None, help="Only these questions, by Harbor task id.")
    score_parser = commands.add_parser("score", help="Score a results file with the original get_answer.")
    score_parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "prepare":
        count = prepare(args.benchmark_dir, args.task_ids)
        print(f"Wrote {count} questions to {args.benchmark_dir / DATA_FILE}")
    else:
        total = score(args.results)["total"]
        records = [json.loads(line) for line in args.results.read_text(encoding="utf-8").split("\n") if line.strip()]
        failed = sum(1 for record in records if record.get("Response") == "Failed!!!")
        print(
            f"correct {total['correct_num']} / scored {total['total_num']} = {total['acc']}%; failed calls left out: {failed}"
        )


if __name__ == "__main__":
    main()
