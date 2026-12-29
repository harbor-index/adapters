"""Time grade.score on an unclosed <answer> followed by N newlines, with right and wrong replies as controls."""

import importlib.util
import time
from pathlib import Path

from spatialviz_bench import source

GRADE_FILE = Path(__file__).parents[2] / "src/spatialviz_bench/task-template/tests/grade.py"
spec = importlib.util.spec_from_file_location("spatialviz_grade", GRADE_FILE)
grade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grade)

record = source.load_questions()[0].record
wrong = next(letter for letter in "ABCD" if letter != record["Answer"])
print("task question", record["Image_id"], "gold", record["Answer"])
print("right reply:", grade.score(record, f"<answer>{record['Answer']}</answer>")[:2])
print("wrong reply:", grade.score(record, f"<answer>{wrong}</answer>")[:2])
for newline_count in (1000, 2000, 4000, 8000):
    started = time.process_time()
    correct, scored, _ = grade.score(record, "<answer>" + "\n" * newline_count)
    print(f"{newline_count} newlines: score ({correct}, {scored}), {time.process_time() - started:.1f} s CPU", flush=True)
