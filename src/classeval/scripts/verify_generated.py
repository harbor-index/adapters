"""Local verifier regression evidence. For official oracle evidence use Harbor."""
from __future__ import annotations
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--candidate", choices=["oracle", "starter"], default="oracle")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    dataset = args.dataset.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    tasks = sorted(p for p in dataset.iterdir() if (p/"task.toml").is_file())

    def run(task):
        destination = output/task.name
        destination.mkdir(exist_ok=True)
        candidate = task/("solution" if args.candidate == "oracle" else "environment")/"solution.py"
        if args.candidate == "oracle":
            offline = candidate.with_name("offline_oracle.py")
            if offline.is_file():
                candidate = offline
        command = [args.python, str(task/"tests/grade.py"), "--candidate", str(candidate), "--tests-dir", str(task/"tests"), "--output-dir", str(destination)]
        try:
            process = subprocess.run(command,capture_output=True,text=True,timeout=180,env=dict(os.environ,OPENBLAS_NUM_THREADS="1"))
            (destination/"stdout.log").write_text(process.stdout)
            (destination/"stderr.log").write_text(process.stderr)
            path = destination/"details.json"
            if process.returncode or not path.exists():
                result = {"reward": None, "error": process.stderr[-2000:] or "missing verifier result"}
            else:
                result = json.loads(path.read_text(encoding="utf-8"))
            result["returncode"] = process.returncode
        except subprocess.TimeoutExpired:
            result = {"reward": None, "error": "local verifier timeout"}
        return {"task":task.name,**result}

    results=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for result in pool.map(run,tasks):
            results.append(result)
            score = result["reward"] if result["reward"] is not None else "UNSCORED"
            print(f"{len(results)}/{len(tasks)} {result['task']}: {score}", flush=True)
    summary={"kind":"local-verifier-regression","harbor_container_run":False,"candidate":args.candidate,"total":len(results),"passed":sum(r["reward"]==1 for r in results),"unscored":sum(r["reward"] is None for r in results),"results":results}
    (output/"summary.json").write_text(json.dumps(summary,indent=2))
    print(json.dumps({k:v for k,v in summary.items() if k!="results"}))
    if summary["unscored"] or (args.candidate=="oracle" and summary["passed"]!=summary["total"]):
        raise SystemExit(1)

if __name__=="__main__":
    main()
