"""Private verifier; never execute submitted code or trust agent-written rewards."""
import json
from pathlib import Path
from scoring import grade_workbook

logs = Path("/logs/verifier")
logs.mkdir(parents=True, exist_ok=True)
# Harbor 0.27 restores declared artifacts at their original source paths.
result = grade_workbook("/workspace/workbook.xlsx", "/tests/target.xlsx", "/tests/initial.xlsx")
(logs / "details.json").write_text(json.dumps(result, indent=2), encoding="utf8")
(logs / "reward.txt").write_text(str(result["cell_grade"]), encoding="utf8")
print(json.dumps({"cell_grade": result["cell_grade"], "missing_output": result["missing_output"]}))
