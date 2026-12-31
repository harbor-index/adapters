"""Rescore saved Python file contents in the original ClassEval JSON schema."""
from __future__ import annotations
import argparse
import base64
import binascii
import hashlib
import json
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile

from classeval.adapter import ClassEvalAdapter, get_upstream

def main():
    parser=argparse.ArgumentParser(description="Rescore saved Python files, not raw Markdown/chat completions.")
    parser.add_argument("--predictions",type=Path,required=True,help="JSON with exactly one Python file body per task")
    parser.add_argument("--generation-manifest", type=Path,
                        help="Optional independent agent-only collection manifest; verify artifact hashes")
    parser.add_argument("--upstream-dir",type=Path,required=True)
    parser.add_argument("--output-dir",type=Path,required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--split", choices=["verified", "full", "parity"],
                           help="Expected predictions, default: parity")
    selection.add_argument("--task-ids", nargs="+", help="Explicit expected task IDs")
    parser.add_argument("--backend", choices=["docker", "trusted-local"], default="docker",
                        help="Docker offline isolation is required for untrusted model-generated files")
    parser.add_argument("--python",default=sys.executable,
                        help="Interpreter with pinned evaluation dependencies for trusted-local only")
    args=parser.parse_args()
    records=json.loads(args.predictions.read_text(encoding="utf-8"))
    if not isinstance(records,list) or not records:
        raise ValueError("Predictions must be a nonempty list of upstream-format records")
    ids=[r["task_id"] for r in records]
    if len(ids)!=len(set(ids)):
        raise ValueError("Duplicate prediction task IDs")
    bodies = {}
    for row in records:
        task_id = row["task_id"]
        if "predict_base64" in row:
            if not args.generation_manifest or "predict" in row or not isinstance(row["predict_base64"], str):
                parser.error("Base64 file contents require an independent generation manifest and no text prediction")
            try:
                bodies[task_id] = base64.b64decode(row["predict_base64"], validate=True)
            except (ValueError, binascii.Error):
                parser.error(f"{task_id}: invalid base64 file contents")
        else:
            predictions = row.get("predict")
            if not isinstance(predictions,list) or len(predictions)!=1 or not isinstance(predictions[0],str):
                parser.error("This pass@1 scorer requires exactly one Python file body per task")
            # Standalone callers must not accidentally score Markdown chat outputs.
            # A verified artifact, by contrast, is raw file material even if fenced.
            if not args.generation_manifest and predictions[0].lstrip().startswith((chr(96)*3, "~~~")):
                parser.error(f"{task_id}: expected Python file contents, not a Markdown-fenced chat response")
            try:
                bodies[task_id] = predictions[0].encode("utf-8")
            except UnicodeEncodeError:
                parser.error(f"{task_id}: unencodable text prediction; use verified base64 file artifact")
    # Require exactly the intended task set; being handed only the successful
    # submissions must never silently inflate an evaluation denominator.
    selector = ClassEvalAdapter(args.output_dir, upstream_dir=args.upstream_dir,
                                split=("full" if args.task_ids else args.split or "parity"),
                                task_ids=args.task_ids)
    expected = {r["task_id"] for r in selector.selected_rows()}
    found = set(ids)
    if found != expected:
        parser.error(f"Prediction task set mismatch: missing={sorted(expected-found)}, "
                     f"unexpected={sorted(found-expected)}")
    generation_manifest_hash = None
    if args.generation_manifest:
        manifest_bytes = args.generation_manifest.read_bytes()
        manifest = json.loads(manifest_bytes)
        generation_tasks = manifest.get("tasks", {})
        if (manifest.get("kind") != "independent-agent-only-file-artifact-collection"
                or manifest.get("verifier_disabled") is not True
                or set(generation_tasks) != found):
            parser.error("Generation manifest has an incompatible provenance or task set")
        for row in records:
            task = generation_tasks[row["task_id"]]
            encoding = "base64" if "predict_base64" in row else "utf-8"
            if task.get("artifact_encoding", "utf-8") != encoding:
                parser.error(f"Generation artifact encoding mismatch: {row['task_id']}")
            digest = hashlib.sha256(bodies[row["task_id"]]).hexdigest()
            if digest != generation_tasks[row["task_id"]]["solution_sha256"]:
                parser.error(f"Generation artifact hash mismatch: {row['task_id']}")
        generation_manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    output=args.output_dir.resolve();output.mkdir(parents=True,exist_ok=False)
    results=[]
    with tempfile.TemporaryDirectory(prefix="classeval-original-", dir=output) as temporary:
        root=Path(temporary)
        upstream = get_upstream(args.upstream_dir)
        upstream_rows = {r["task_id"]: r for r in
                         json.loads((upstream/"data/ClassEval_data.json").read_text(encoding="utf-8"))}
        template = Path(__file__).resolve().parents[1] / "src/classeval/task-template"
        grade_script = template / "tests/grade.py"
        # Stage directly from the pinned upstream dataset, not from the
        # Harbor task generator or any generated task directory. Both sides
        # intentionally share the file-only evaluation shim and pinned
        # upstream AutoTest implementation.
        trusted = root / "upstream"
        trusted.mkdir()
        for file in ("test_pipeline.py", "path_util.py"):
            shutil.copyfile(upstream/"classeval_evaluation"/file, trusted/file)
        image = None
        if args.backend == "docker":
            # Build the same offline verifier base independently from its
            # template; per-task trusted data is mounted from upstream JSON.
            context = root / "verifier-image"
            shutil.copytree(template / "tests", context,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            shutil.copytree(trusted, context / "upstream")
            for filename in ("requirements.txt", "install_nltk_data.py", "nltk_resources.json"):
                shutil.copyfile(template/"environment"/filename, context/filename)
            image = subprocess.check_output(["docker", "build", "-q", str(context)], text=True).strip()
        for row in records:
            name=row["task_id"].lower().replace("_","-")
            candidate=root/(name+".py");candidate.write_bytes(bodies[row["task_id"]])
            row_data = upstream_rows[row["task_id"]]
            tests_dir = root / name
            tests_dir.mkdir()
            (tests_dir/"upstream").symlink_to(trusted, target_is_directory=True)
            metadata = {k: row_data[k] for k in ("task_id", "class_name", "test_classes", "import_statement")}
            (tests_dir/"task_data.json").write_text(json.dumps(metadata), encoding="utf-8")
            (tests_dir/"test_code.txt").write_text(row_data["test"], encoding="utf-8")
            destination=output/name
            if args.backend == "docker":
                # Agent-generated code only runs inside a network-disabled
                # container. Do not mount the host's credential environment,
                # source tree or canonical output directory.
                command = ["docker", "run", "--rm", "--network", "none", "--cpus", "1", "--memory", "2g",
                           "-v", f"{candidate}:/app/solution.py:ro",
                           "-v", f"{tests_dir/'task_data.json'}:/tests/task_data.json:ro",
                           "-v", f"{tests_dir/'test_code.txt'}:/tests/test_code.txt:ro",
                           image, "bash", "-c", "bash /tests/test.sh >/dev/null && cat /logs/verifier/details.json"]
                proc = subprocess.run(command, capture_output=True, text=True, timeout=180)
                if proc.returncode:
                    raise RuntimeError(f"{row['task_id']}: isolated verifier failed: {proc.stderr.strip()}")
                result = json.loads(proc.stdout)
                destination.mkdir()
                (destination/"details.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                (destination/"reward.txt").write_text(f"{result['reward']}\n", encoding="utf-8")
            else:
                proc=subprocess.run([args.python,str(grade_script),"--candidate",str(candidate),"--tests-dir",str(tests_dir),"--output-dir",str(destination)],capture_output=True,text=True,timeout=180)
                if proc.returncode:
                    raise RuntimeError(f"{row['task_id']}: verifier failed: {proc.stderr.strip()}")
                result=json.loads((destination/"details.json").read_text(encoding="utf-8"))
            results.append({"task_id":row["task_id"],"reward":result["reward"]})
    summary={"kind":"saved-prediction-rescoring-only","original_agent_run":False, "source":"pinned-original-dataset-direct","generation_manifest_sha256":generation_manifest_hash,"generation_artifacts_verified":generation_manifest_hash is not None,"backend":args.backend, "verifier_image":image,"n":len(results),"class_pass_at_1":sum(r["reward"] for r in results)/len(results),"results":results}
    (output/"summary.json").write_text(json.dumps(summary,indent=2), encoding="utf-8")
    print(json.dumps(summary))

if __name__=="__main__":
    main()
