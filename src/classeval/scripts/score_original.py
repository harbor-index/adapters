"""Score original-format [{task_id,predict:[code,...]}] without editing upstream."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from classeval.adapter import ClassEvalAdapter

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--predictions",type=Path,required=True)
    parser.add_argument("--upstream-dir",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    parser.add_argument("--python",default=sys.executable,help="Interpreter with pinned evaluation dependencies")
    args=parser.parse_args()
    records=json.loads(args.predictions.read_text())
    if not isinstance(records,list) or not records:
        raise ValueError("Predictions must be a nonempty list of upstream-format records")
    ids=[r["task_id"] for r in records]
    if len(ids)!=len(set(ids)):
        raise ValueError("Duplicate prediction task IDs")
    output=args.output_dir.resolve();output.mkdir(parents=True,exist_ok=True)
    results=[]
    with tempfile.TemporaryDirectory(prefix="classeval-original-") as temporary:
        root=Path(temporary)
        ClassEvalAdapter(root/"tasks",upstream_dir=args.upstream_dir,task_ids=ids,split="full").run()
        for row in records:
            predictions=row["predict"]
            if not isinstance(predictions,list) or len(predictions)!=1 or not isinstance(predictions[0],str):
                raise ValueError("This pass@1 scorer requires exactly one string prediction per task")
            name=row["task_id"].lower().replace("_","-")
            candidate=root/(name+".py");candidate.write_text(predictions[0])
            task=root/"tasks"/name;destination=output/name
            proc=subprocess.run([args.python,str(task/"tests/grade.py"),"--candidate",str(candidate),"--tests-dir",str(task/"tests"),"--output-dir",str(destination)],capture_output=True,text=True,timeout=180)
            result=json.loads((destination/"details.json").read_text())
            results.append({"task_id":row["task_id"],"reward":result["reward"]})
    summary={"kind":"saved-prediction-rescoring-only","original_agent_run":False,"n":len(results),"class_pass_at_1":sum(r["reward"] for r in results)/len(results),"results":results}
    (output/"summary.json").write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary))

if __name__=="__main__":
    main()
