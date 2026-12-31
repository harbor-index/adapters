"""Run a pinned native scenario in its separate disposable Docker evaluation container."""
import json
import os
from pathlib import Path
import runpy
import sys
import uuid

from .sii_history import monitor_bridge, native_sdk_compat
from .pins import fingerprint, PINS


def report_files(root):
    """Only consider official model-directory outputs, never pre-existing reports."""
    reports = {}
    for path in root.glob("*/meta_eval.json"):
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
            continue
        info = path.stat()
        reports[str(path)] = (info.st_mtime_ns, info.st_size)
    return reports


def main():
    if not Path("/.dockerenv").exists() or len(sys.argv) < 3:
        raise SystemExit("Usage (inside native Docker container): native_checked RECEIPT eval_task.py [args]")
    receipt, script = map(Path, sys.argv[1:3])
    if not script.is_absolute() or script.name != "eval_task.py":
        raise SystemExit("Expected absolute path to the pinned native eval_task.py")
    scenario_fingerprint = fingerprint(script.parent)
    if scenario_fingerprint not in PINS.values():
        raise SystemExit("Native inputs do not match a pinned implemented scenario")
    # The native Backend/2 default points outside its task directory. Pass the
    # verified scenario description explicitly, and reject alternate inputs.
    native_args = sys.argv[3:]
    description = script.parent / "description.json"
    declared = []
    for i, arg in enumerate(native_args):
        if arg == "--description":
            if i + 1 == len(native_args):
                raise SystemExit("Missing native description value")
            declared.append(native_args[i + 1])
        elif arg.startswith("--description="):
            declared.append(arg.split("=", 1)[1])
    if len(declared) > 1 or any((script.parent / value).resolve() != description.resolve()
                               for value in declared):
        raise SystemExit("Native description must be the pinned scenario file")
    if not declared:
        native_args.extend(["--description", str(description)])
    run_id = str(uuid.uuid4())
    before = report_files(script.parent)
    log = receipt.open("x", encoding="utf-8")
    native_sdk_compat()
    audit = monitor_bridge()
    sys.argv = [str(script), *native_args]
    sys.path.insert(0, str(script.parent))
    os.chdir(script.parent)
    status = 0
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        status = 0 if exc.code in (None, 0) else 1
    except BaseException:
        status = 1
        raise
    finally:
        # A native exception, absent bridge, or incomplete request is invalid even
        # if the evaluator catches the exception or writes a numeric score.
        fresh_report = any(before.get(path) != stamp
                           for path, stamp in report_files(script.parent).items())
        valid = audit.valid and status == 0 and fresh_report
        print(json.dumps({"run_id": run_id, "scenario_fingerprint": scenario_fingerprint,
                          "model_name": next(iter(audit.models)) if len(audit.models) == 1 else None,
                          "sii_failure_codes": list(audit), "bridge_started": audit.started,
                          "query_requests": audit.requests, "completed_queries": audit.completed,
                          "native_exit_code": status, "fresh_report": fresh_report,
                          "valid": valid, "provider_failed": any(code in (75, 77) for code in audit),
                          "unattributed_runner_failure": not valid and not any(code in (75, 77) for code in audit)}), file=log)
        log.close()
        if not valid:
            raise SystemExit(75)



if __name__ == "__main__":
    main()
