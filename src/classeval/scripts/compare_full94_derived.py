"""Recompute full94 parity arithmetic from a public derived score table.

No raw artifacts, credentials, provider calls, dependencies or Harbor runtime
are needed. This verifies numerical consistency, not authenticity of private
candidate files or formal semantic equivalence of graders.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import statistics
FIELDS={"task_id","repeat","side","reward","unchanged_starter","length_finish_count","terminal_finish_reason","scored_agent_exception"}
IDS={f"ClassEval_{i}" for i in range(100)}-{f"ClassEval_{i}" for i in (17,48,51,58,69,97)}
SIDES=("original","harbor")
EXCEPTIONS={None,"NonZeroAgentExitCodeError","AgentTimeoutError","ContextWindowExceededError","OutputTokenExceededError","ContextLengthExceededError","OutputLengthExceededError","AgentSafetyRefusalError","ContentPolicyViolationError"}
def need(v,message):
    if not v:raise ValueError(message)
def compare(table):
    rows=table["rows"]
    need(len(rows)==564,"Expected exactly 564 rows")
    values={}
    for r in rows:
        need(set(r)==FIELDS and r["task_id"] in IDS and type(r["repeat"]) is int and r["repeat"] in (1,2,3) and r["side"] in SIDES and type(r["reward"]) is int and r["reward"] in (0,1) and type(r["unchanged_starter"]) is bool and type(r["length_finish_count"]) is int and r["length_finish_count"]>=0 and r["terminal_finish_reason"] in (None,"stop","length","tool-calls","content-filter","error","unknown","other") and r["scored_agent_exception"] in EXCEPTIONS,"Invalid derived row")
        k=(r["task_id"],r["repeat"],r["side"])
        need(k not in values,"Duplicate slot");values[k]=r["reward"]
    need(set(values)=={(t,n,s) for t in IDS for n in (1,2,3) for s in SIDES},"Unexpected slot set")
    scores={};runs={}
    for side in SIDES:
        counts=[sum(values[(t,n,side)] for t in IDS) for n in (1,2,3)]
        v=[x/94 for x in counts];runs[side]=v
        scores[side]={"passed_per_repeat":counts,"task_count_per_repeat":94,"run_scores":v,"mean":statistics.mean(v),"sample_sem":statistics.stdev(v)/math.sqrt(3),"range":[min(v),max(v)]}
    pairs=[(values[(t,n,"original")],values[(t,n,"harbor")]) for t in IDS for n in (1,2,3)]
    o,h=runs["original"],runs["harbor"]
    return {"scores":scores,"paired_task_repeat_total":282,"paired_agreement_count":sum(a==b for a,b in pairs),"paired_outcomes":{"both_pass":sum(a==b==1 for a,b in pairs),"both_fail":sum(a==b==0 for a,b in pairs),"original_only_pass":sum(a==1 and b==0 for a,b in pairs),"harbor_only_pass":sum(a==0 and b==1 for a,b in pairs)},"paired_run_mse_fraction_scale":statistics.mean((a-b)**2 for a,b in zip(o,h)),"paired_ranges_overlap":max(min(o),min(h))<=min(max(o),max(h)),"formal_parity_verified":False}
def diagnostics(rows):
    return {"valid_trials":len(rows),"unchanged_starter_trials":sum(r["unchanged_starter"] for r in rows),"length_finish_trials":sum(r["length_finish_count"]>0 for r in rows),"length_finish_events":sum(r["length_finish_count"] for r in rows),"terminal_length_trials":sum(r["terminal_finish_reason"]=="length" for r in rows),"missing_terminal_finish_trials":sum(r["terminal_finish_reason"] is None for r in rows),"terminal_finish_counts":dict(collections.Counter(r["terminal_finish_reason"] or "missing" for r in rows)),"scored_exception_counts":dict(collections.Counter(r["scored_agent_exception"] for r in rows if r["scored_agent_exception"]))}
def check(table,aggregate):
    c=compare(table);need(c==aggregate["comparison"],"Aggregate numerical metrics mismatch")
    d=aggregate["diagnostics"];rows=table["rows"]
    groups=[(rows,d["all"]), (rows[:4],d["initial_four"]),(rows[:18],d["sanity_18"])]
    for side in SIDES:groups.append(([r for r in rows if r["side"]==side],d["by_side"][side]))
    for task in ("ClassEval_53","ClassEval_77"):
        for side in SIDES:
            rr=[r for r in rows if r["task_id"]==task and r["side"]==side];dest=d["targeted_ClassEval_53_77"][task][side]
            need(sum(r["reward"] for r in rr)==dest["passed"],"Targeted pass count mismatch");groups.append((rr,dest))
    for rr,dest in groups:
        need(all(dest[k]==v for k,v in diagnostics(rr).items()),"Aggregate diagnostic count mismatch")
    return c
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--scores",type=Path,required=True);ap.add_argument("--aggregate",type=Path,required=True);args=ap.parse_args()
    b=args.scores.read_bytes();a=json.loads(args.aggregate.read_text(encoding="utf-8"))
    need(hashlib.sha256(b).hexdigest()==a["derived_score_table"]["sha256"],"Derived table checksum mismatch")
    print(json.dumps(check(json.loads(b),a),indent=2))
if __name__=="__main__":main()
