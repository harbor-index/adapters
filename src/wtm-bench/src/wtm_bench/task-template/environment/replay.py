"""Replay editing operations through the unchanged upstream Python executor."""
import argparse
import json
from pathlib import Path
from executor import execute_python_local


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operations", type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("/workspace"))
    parser.add_argument("--trace", type=Path, default=Path("/workspace/tool-history.json"))
    args = parser.parse_args()
    operations = json.loads(args.operations.read_text(encoding="utf8"))
    history = []
    for code in operations["codes"]:
        result = execute_python_local(code=code, workbook_path="workbook.xlsx",
                                      output_path="workbook.xlsx", workbooks_dir=str(args.workspace), timeout=60)
        history.append({"code": code, "success": result["success"], "output": result["output"]})
        args.trace.write_text(json.dumps(history, indent=2), encoding="utf8")
        print(f"Tool call {len(history)}: success={result['success']}", flush=True)
        if not result["success"]:
            print(result["output"], flush=True)
    if not history or not all(x["success"] for x in history):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
