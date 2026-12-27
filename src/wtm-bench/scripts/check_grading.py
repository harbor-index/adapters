"""Offline differential checks against pinned benchmark.run_task; no model calls.

Only the chat responses are scripted. Tool execution, success flags, workbook
outputs, and grading are obtained by actually running the upstream loop.
"""
import argparse
import json
import sys
from pathlib import Path
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    upstream = args.upstream_dir.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path[:0] = [str(upstream), str(upstream / "grader")]
    import benchmark
    from wtm_bench.scoring import grade_workbook, score_rollout
    from grader.scorer_v2 import compute_reward
    import pyarrow.parquet as pq

    rows = pq.read_table(upstream / "data/Backward_EnronFuse_v3/enronfuse_150_test.parquet").to_pylist()
    row = next(r for r in rows if r["extra_info"]["task"] == "Backward_EnronFuse.2320")
    good = """import openpyxl
from openpyxl.chart import LineChart, Reference
wb = openpyxl.load_workbook('sheet.xlsx')
ws = wb['6']
chart = LineChart()
chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=6, max_row=177), titles_from_data=True)
chart.set_categories(Reference(ws, min_col=1, min_row=7, max_row=177))
ws.add_chart(chart, 'E2')
wb.save('sheet.xlsx')
"""
    cases = {
        "known_good_edit": [good],
        "unchanged": ["import openpyxl\nwb=openpyxl.load_workbook('sheet.xlsx')\nwb.save('sheet.xlsx')"],
        "wrong_chart_reference": [good.replace("max_row=177", "max_row=100")],
        "partial_credit": [good.replace("max_col=3", "max_col=2")],
        "failed_execution": ["raise RuntimeError('deliberate negative control')"],
        "failure_then_success": ["raise RuntimeError('deliberate negative control')", good],
        "missing_output": ["import os\nos.remove('sheet.xlsx')"],
        "invalid_output": ["with open('sheet.xlsx', 'wb') as stream: stream.write(b'not an Excel workbook')"],
        "no_tool_calls": [],
    }
    report = []
    for label, codes in cases.items():
        responses = [{"choices": [{"message": {"role": "assistant", "content": "",
                     "tool_calls": [{"id": f"call-{i}", "type": "function", "function": {
                         "name": "excel_execute_python", "arguments": json.dumps({"code": code})}}]}}]}
                     for i, code in enumerate(codes)]
        responses.append({"choices": [{"message": {"role": "assistant", "content": "Done"}}]})
        with patch.object(benchmark, "chat_completion", side_effect=responses):
            native = benchmark.run_task(None, "offline-scripted", label, row,
                                        str(output / "work"), str(output / "native"), max_turns=10)
        statuses = [msg["success"] for msg in native["messages"] if msg["role"] == "tool"]
        initial = upstream / row["extra_info"]["initial_filepath"]
        target = upstream / row["extra_info"]["gt_filepath"]
        # Upstream persists a workbook only following a successful tool execution.
        generated = Path(native["generated_filepath"]) if native["generated_filepath"] else output / "absent.xlsx"
        adapted = score_rollout(generated, target, initial, statuses)
        fields = ["cell_grade", "score", "step_reward", "any_success", "tool_rewards"]
        assert {k: native[k] for k in fields} == adapted, (label, native, adapted)
        workbook = grade_workbook(generated, target, initial)
        if generated.is_file() and label != 'invalid_output':
            direct = round(min(1.0, compute_reward(str(generated), str(target), str(initial), mode="values_only").total_reward), 4)
            assert workbook["cell_grade"] == direct
        report.append({"case": label, "native": {k: native[k] for k in fields},
                       "adapter": adapted, "workbook_metric": workbook["cell_grade"],
                       "recorded_execution_successes": statuses, "equal": True})
        trace_dir = output / "traces"
        trace_dir.mkdir(exist_ok=True)
        # Keep only executed program text/statuses here, not workbook context or data.
        trace = {"codes": codes, "tool_successes": statuses}
        (trace_dir / f"{label}.json").write_text(json.dumps(trace, indent=2), encoding="utf8")
        print(label, adapted, flush=True)
        (output / "grading-comparison.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    assert report[0]["native"]["cell_grade"] == 1.0
    assert any(0 < r["native"]["cell_grade"] < 1 for r in report)
    print(f"PASS: {len(report)} native/adapter rollout comparisons; workbook inputs identical")


if __name__ == "__main__":
    main()
