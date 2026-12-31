"""Recompute exploratory discordance statistics from published derived rows."""
from __future__ import annotations
import argparse,collections,hashlib,json
from pathlib import Path
from compare_full94_derived import compare

def need(v,msg):
    if not v:raise ValueError(msg)

def analyze(scores, plan, replay):
    compare(scores)
    rows=scores["rows"];D={(r["task_id"],r["repeat"],r["side"]):r for r in rows}
    tasks=sorted({r["task_id"] for r in rows},key=lambda x:int(x.rsplit("_",1)[1]))
    strata={t:k for k,v in plan["fallback_strata"].items() for t in v["ordered_pool"]}
    need(set(strata)==set(tasks),"Unexpected caveat strata")
    pairs=[(D[t,r,"original"],D[t,r,"harbor"]) for t in tasks for r in (1,2,3)]
    diff=[(a,b) for a,b in pairs if a["reward"]!=b["reward"]];out=[]
    bytask=collections.Counter(a["task_id"] for a,b in diff)
    for t,n in bytask.items():
        ss=[(D[t,r,"original"],D[t,r,"harbor"]) for r in (1,2,3)]
        o=[a["reward"] for a,b in ss];h=[b["reward"] for a,b in ss]
        out.append({"task_id":t,"original_passes":sum(o),"harbor_passes":sum(h),"discordant_repeats":[r for r in (1,2,3) if o[r-1]!=h[r-1]],"direction_by_repeat":[f"{o[r-1]}/{h[r-1]}" for r in (1,2,3) if o[r-1]!=h[r-1]],"caveat_stratum":strata[t],"original_repeat_varies":len(set(o))>1,"harbor_repeat_varies":len(set(h))>1})
    fail=[a if a["reward"]==0 else b for a,b in diff]
    expected={(a["task_id"],a["repeat"],s):D[a["task_id"],a["repeat"],s]["reward"] for a,b in diff for s in ("original","harbor")}
    rr=replay["replays"];got={}
    for row in rr:
        need(set(row)=={"task_id","repeat","artifact_from","graded_with","recorded_reward","replay_reward","tests_run_matches","candidate_status_matches","timeout_count_matches"},"Unexpected private replay fields")
        k=(row["task_id"],row["repeat"],row["artifact_from"])
        need(k in expected and k not in got and row["graded_with"]!=k[2] and row["graded_with"] in ("original","harbor") and row["recorded_reward"]==expected[k] and type(row["replay_reward"]) is int and row["replay_reward"] in (0,1),"Replay mismatch/duplicate")
        got[k]=row["replay_reward"]
    need(set(got)==set(expected),"Incomplete replay set")
    return {"paired_count":len(pairs),"discordant_pairs":len(diff),"discordant_tasks":len(out),"original_only":sum(a["reward"]==1 for a,b in diff),"harbor_only":sum(b["reward"]==1 for a,b in diff),"discordant_by_repeat":{str(i):sum(a["repeat"]==i for a,b in diff) for i in (1,2,3)},"discordant_by_stratum":{s:{"discordant":sum(strata[a["task_id"]]==s for a,b in diff),"pair_denominator":3*len(v["ordered_pool"])} for s,v in plan["fallback_strata"].items()},"discordant_tasks_with_any_repeat_variability":sum(x["original_repeat_varies"] or x["harbor_repeat_varies"] for x in out),"discordant_tasks_with_both_sides_variable":sum(x["original_repeat_varies"] and x["harbor_repeat_varies"] for x in out),"failed_side_diagnostics":{"unchanged":sum(a["unchanged_starter"] for a in fail),"any_length":sum(a["length_finish_count"]>0 for a in fail),"unchanged_and_length":sum(a["unchanged_starter"] and a["length_finish_count"]>0 for a in fail),"scored_exceptions":sum(a["scored_agent_exception"] is not None for a in fail),"terminal_stop":sum(a["terminal_finish_reason"]=="stop" for a in fail)},"by_task":out,"cross_replay":{"total":len(rr),"matches":sum(r["recorded_reward"]==r["replay_reward"] for r in rr),"harbor_to_original_matches":sum(r["recorded_reward"]==r["replay_reward"] and r["artifact_from"]=="harbor" for r in rr),"original_to_harbor_matches":sum(r["recorded_reward"]==r["replay_reward"] and r["artifact_from"]=="original" for r in rr),"tests_run_matches":sum(r["tests_run_matches"] for r in rr),"candidate_status_matches":sum(r["candidate_status_matches"] for r in rr),"timeout_count_matches":sum(r["timeout_count_matches"] for r in rr)}}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--scores",type=Path,required=True);p.add_argument("--plan",type=Path,required=True);p.add_argument("--replay",type=Path,required=True);a=p.parse_args()
    read=lambda f:json.loads(f.read_text(encoding="utf-8"))
    replay=read(a.replay)
    need(hashlib.sha256(a.scores.read_bytes()).hexdigest()==replay["derived_score_table_sha256"],"Score table hash mismatch")
    result=analyze(read(a.scores),read(a.plan),replay)
    need(result==replay["analysis"],"Recorded exploratory aggregate mismatch")
    print(json.dumps(result,indent=2))
if __name__=="__main__":main()
