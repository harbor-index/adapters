"""Compare the original and Harbor sides of one sanity run, question by question.

    python3 compare_sanity.py RUN_NAME   (from ~/sv on the server)
"""

import glob
import json
import re
import sys

run = sys.argv[1]


def task_id(record):
    raw = f"{record['Task']}-{record['Level']}-{record['Image_id']}".lower()
    return re.sub(r"[^a-z0-9]+", "-", raw).strip("-")


original = {}
for line in open(f"parity/{run}/original/results_gpt-4o-2024-08-06.jsonl", encoding="utf-8"):
    if line.strip():
        record = json.loads(line)
        original[task_id(record)] = (record["Answer"], record.get("FinalAnswer"), record.get("Response"))

harbor = {}
for trial_dir in glob.glob(f"jobs/{run}-harbor/*/"):
    report = json.load(open(trial_dir + "verifier/report.json"))
    call = json.load(open(trial_dir + "agent/call.json"))
    name = json.load(open(trial_dir + "result.json"))["task_name"].split("__", 1)[1]
    harbor[name] = (report["gold"], report["final_answer"], report["reward"], [a["status"] for a in call["attempts"]])

if sorted(original) != sorted(harbor):
    raise SystemExit(f"Question sets differ: {sorted(set(original) ^ set(harbor))}")

print("task_id | gold | original | harbor | same answer | harbor attempts")
same_answer = 0
for current_task in sorted(original):
    gold, original_answer, original_response = original[current_task]
    harbor_gold, harbor_answer, reward, attempts = harbor[current_task]
    if gold != harbor_gold:
        raise SystemExit(f"Gold differs for {current_task}: {gold} vs {harbor_gold}")
    if original_response == "Failed!!!":
        raise SystemExit(f"Original call failed for {current_task}")
    same_answer += original_answer == harbor_answer
    print(current_task, "|", gold, "|", original_answer, "|", harbor_answer, "|", original_answer == harbor_answer, "|", attempts)

original_correct = sum(1 for current_task in original if original[current_task][0] == original[current_task][1])
harbor_correct = sum(harbor[current_task][2] for current_task in harbor)
print(f"questions {len(original)}; original correct {original_correct}; harbor correct {harbor_correct}; "
      f"same extracted answer {same_answer}/{len(original)}")
