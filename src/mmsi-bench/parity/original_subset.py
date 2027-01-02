"""Run chosen MMSI-Bench questions through the official harness, unchanged.

Uses the harness's own functions: build_dataset("MMSI_Bench"),
infer_data_api(..., index_set=...) and MMSIBenchDataset.evaluate on an xlsx of
those rows, built as run.py builds its result file. It also writes
predictions.jsonl in the work dir: one row per question with the prediction,
the harness's score and whether the call failed (the harness's fail message),
which parity/score_runs.py reads.

--model takes a model name from vlmeval/config.py. --model-id builds GPT4V
with the settings of the config entry for gpt-4.1-2025-04-14 and another
model, with --max-tokens and --timeout (GPT4V's max_tokens and timeout).

Run it with the venv from setup_original.sh, from the mmsi-bench checkout,
with LMUData pointing at the folder holding MMSI_bench.tsv, e.g.

    cd <workdir>/mmsi-bench && LMUData=<workdir>/LMUData \\
        <workdir>/venv/bin/python <this file> --model gpt-4.1-2025-04-14 \\
        --ids-file ids.txt --work-dir out
"""

import argparse
import json
import logging
import os
import os.path as osp
import re
from pathlib import Path

_KEY_IN_LOG = re.compile(r"(API Key: )\S+")
FAIL_MSG = "Failed to obtain answer via API."  # vlmeval/inference.py line 8


def mask_api_keys() -> None:
    """Mask the API key in log messages: the harness logs it (vlmeval/api/gpt.py line 146)."""
    make_record = logging.getLogRecordFactory()

    def masked(*args, **kwargs):
        record = make_record(*args, **kwargs)
        if isinstance(record.msg, str):
            record.msg = _KEY_IN_LOG.sub(r"\1[redacted]", record.msg)
        return record

    logging.setLogRecordFactory(masked)


def check_api_key() -> None:
    """Stop before the harness's own check, whose message prints the key (gpt.py line 98)."""
    if not os.environ.get("OPENAI_API_KEY", "").startswith("sk-"):
        raise SystemExit("OPENAI_API_KEY must be set and start with 'sk-', as the harness requires.")


def config_entry_kwargs(model_id: str, max_tokens: int = 2048, timeout: float = 60) -> dict:
    """GPT4V arguments of the "gpt-4.1-2025-04-14" entry (vlmeval/config.py lines 200-207).

    The entry leaves max_tokens and timeout at OpenAIWrapper's defaults, 2048 and 60.
    """
    return {"model": model_id, "temperature": 0, "img_size": -1, "img_detail": "high",
            "retry": 10, "verbose": False, "max_tokens": max_tokens, "timeout": timeout}


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--model", help="a model name from vlmeval/config.py")
    which.add_argument("--model-id", help="another model, with the gpt-4.1-2025-04-14 entry's settings")
    parser.add_argument("--max-tokens", type=int, default=2048, help="with --model-id (default 2048)")
    parser.add_argument("--timeout", type=float, default=60, help="seconds, with --model-id (default 60)")
    parser.add_argument("--ids-file", required=True, help="question indices, separated by whitespace")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--nproc", type=int, default=4)
    return parser.parse_args(argv)


def read_ids(path) -> set[int]:
    with open(path, encoding="utf-8") as f:
        ids = {int(x) for x in f.read().split()}
    if not ids:
        raise SystemExit(f"{path} lists no question indices.")
    return ids


def check_work_dir(path) -> None:
    """Refuse a work dir with files in it: the harness reuses the predictions it finds there."""
    if osp.isdir(path) and os.listdir(path):
        raise SystemExit(f"{path} is not empty. Use a new --work-dir for each run: the harness would "
                         "reuse the predictions cached in it (vlmeval/inference.py lines 61-76).")


def write_predictions(rows, path) -> None:
    """One JSON line per question, by index: prediction, the harness's score, failed call or not."""
    lines = []
    for row in sorted(rows, key=lambda r: int(r["index"])):
        prediction = str(row["prediction"])
        lines.append(json.dumps({"index": int(row["index"]), "prediction": prediction,
                                 "score": float(row["score"]), "failed": FAIL_MSG in prediction}))
    Path(path).write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def main(argv=None) -> None:
    args = parse_args(argv)
    wanted = read_ids(args.ids_file)
    check_work_dir(args.work_dir)
    check_api_key()
    mask_api_keys()

    from vlmeval.dataset import build_dataset
    from vlmeval.inference import FAIL_MSG as HARNESS_FAIL_MSG
    from vlmeval.inference import infer_data_api
    from vlmeval.smp import dump, load

    assert HARNESS_FAIL_MSG == FAIL_MSG, HARNESS_FAIL_MSG
    if args.model_id:
        from vlmeval.api import GPT4V

        model = GPT4V(**config_entry_kwargs(args.model_id, args.max_tokens, args.timeout))
        model_name = args.model_id.replace("/", "_")
    else:
        model = model_name = args.model

    dataset = build_dataset("MMSI_Bench")
    index_set = {x for x in dataset.data["index"] if int(x) in wanted}
    missing = wanted - {int(x) for x in index_set}
    if missing:
        raise SystemExit(f"Unknown question indices: {sorted(missing)}")

    os.makedirs(args.work_dir, exist_ok=True)
    preds = infer_data_api(
        model=model,
        work_dir=args.work_dir,
        model_name=model_name,
        dataset=dataset,
        index_set=index_set,
        api_nproc=args.nproc,
    )
    data = dataset.data[dataset.data["index"].isin(index_set)].copy()
    data["prediction"] = [str(preds[x]) for x in data["index"]]
    data.pop("image")
    result_file = osp.join(args.work_dir, f"{model_name}_MMSI_Bench_subset.xlsx")
    dump(data, result_file)
    print(dataset.evaluate(result_file))
    scored = load(result_file.replace(".xlsx", "_score.xlsx"))  # written by evaluate
    write_predictions(scored[["index", "prediction", "score"]].to_dict("records"),
                      osp.join(args.work_dir, "predictions.jsonl"))


if __name__ == "__main__":
    main()
