"""Run chosen MMSI-Bench questions through the official harness, unchanged.

Uses the harness's own functions: build_dataset("MMSI_Bench"),
infer_data_api(..., index_set=...) and MMSIBenchDataset.evaluate on an xlsx of
those rows, built as run.py builds its result file.

Run it with the venv from setup_original.sh, from the mmsi-bench checkout,
with LMUData pointing at the folder holding MMSI_bench.tsv, e.g.

    cd <workdir>/mmsi-bench && LMUData=<workdir>/LMUData \\
        <workdir>/venv/bin/python <this file> --model gpt-4.1-2025-04-14 \\
        --ids-file ids.txt --work-dir out
"""

import argparse
import logging
import os
import os.path as osp
import re

_KEY_IN_LOG = re.compile(r"(API Key: )\S+")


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


def main() -> None:
    from vlmeval.dataset import build_dataset
    from vlmeval.inference import infer_data_api
    from vlmeval.smp import dump

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, help="a model name from vlmeval/config.py")
    parser.add_argument("--ids-file", required=True, help="question indices, separated by whitespace")
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--nproc", type=int, default=4)
    args = parser.parse_args()
    mask_api_keys()
    check_api_key()

    with open(args.ids_file, encoding="utf-8") as f:
        wanted = {int(x) for x in f.read().split()}
    dataset = build_dataset("MMSI_Bench")
    index_set = {x for x in dataset.data["index"] if int(x) in wanted}
    missing = wanted - {int(x) for x in index_set}
    if missing:
        raise SystemExit(f"Unknown question indices: {sorted(missing)}")

    os.makedirs(args.work_dir, exist_ok=True)
    preds = infer_data_api(
        model=args.model,
        work_dir=args.work_dir,
        model_name=args.model,
        dataset=dataset,
        index_set=index_set,
        api_nproc=args.nproc,
    )
    data = dataset.data[dataset.data["index"].isin(index_set)].copy()
    data["prediction"] = [str(preds[x]) for x in data["index"]]
    data.pop("image")
    result_file = osp.join(args.work_dir, f"{args.model}_MMSI_Bench_subset.xlsx")
    dump(data, result_file)
    print(dataset.evaluate(result_file))


if __name__ == "__main__":
    main()
