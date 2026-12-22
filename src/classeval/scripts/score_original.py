"""Rescore saved Python file contents in the original ClassEval JSON schema."""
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
    parser=argparse.ArgumentParser(description="Rescore saved Python files, not raw Markdown/chat completions.")
    parser.add_argument("--predictions",type=Path,required=True,help="JSON with exactly one Python file body per task")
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
    for row in records:
        predictions=row["predict"]
        if not isinstance(predictions,list) or len(predictions)!=1 or not isinstance(predictions[0],str):
            parser.error("This pass@1 scorer requires exactly one Python file body per task")
        # Reject an opening Markdown fence, not fences within valid Python
        # docstrings or other string literals. Do not rewrite file submissions.
        if predictions[0].lstrip().startswith(("```", "~~~")):
            parser.error(f"{row['task_id']}: expected Python file contents, not a Markdown-fenced chat response")
    output=args.output_dir.resolve();output.mkdir(parents=True,exist_ok=True)
    results=[]
    with tempfile.TemporaryDirectory(prefix="classeval-original-") as temporary:
        root=Path(temporary)
        ClassEvalAdapter(root/"tasks",upstream_dir=args.upstream_dir,task_ids=ids,split="full").run()
        for row in records:
            predictions=row["predict"]
            name=row["task_id"].lower().replace("_","-")
            candidate=root/(name+".py");candidate.write_text(predictions[0])
            task=root/"tasks"/name;destination=output/name
            proc=subprocess.run([args.python,str(task/"tests/grade.py"),"--candidate",str(candidate),"--tests-dir",str(task/"tests"),"--output-dir",str(destination)],capture_output=True,text=True,timeout=180)
            if proc.returncode:
                raise RuntimeError(f"{row['task_id']}: verifier failed: {proc.stderr.strip()}")
            result=json.loads((destination/"details.json").read_text())
            results.append({"task_id":row["task_id"],"reward":result["reward"]})
    summary={"kind":"saved-prediction-rescoring-only","original_agent_run":False,"n":len(results),"class_pass_at_1":sum(r["reward"] for r in results)/len(results),"results":results}
    (output/"summary.json").write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary))

if __name__=="__main__":
    main()
