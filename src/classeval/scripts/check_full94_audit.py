"""Verify the additive full94 audit against the immutable derived score table.

This checks public evidence linkage, UUID/hash shape, starter-hash equality,
attempt accounting and descriptive strata; it does not access private files
or independently establish provenance of the candidate hashes.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
from pathlib import Path
import re
from compare_full94_derived import compare

def need(v,message):
    if not v:raise ValueError(message)

def check(table, aggregate, plan, audit):
    need(compare(table)==aggregate["comparison"],"Frozen numerical results mismatch")
    rows=table["rows"]
    keys=lambda r:(r["task_id"],r["repeat"],r["side"])
    expected={keys(r):r for r in rows}
    artifacts=audit["artifact_rows"]
    need(audit["valid_trials"]==len(artifacts)==len(expected)==564 and [keys(r) for r in artifacts]==[keys(r) for r in rows],"Artifact table not exact frozen order")
    uuid=r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
    digest=r"[0-9a-f]{64}"
    ids=set();starters={};unchanged=0
    for r in artifacts:
        need(set(r)=={"task_id","repeat","side","trial_id","solution_sha256","starter_sha256"} and re.fullmatch(uuid,r["trial_id"]) and r["trial_id"] not in ids and re.fullmatch(digest,r["solution_sha256"]) and re.fullmatch(digest,r["starter_sha256"]),"Invalid artifact identity/hash")
        ids.add(r["trial_id"])
        need(starters.setdefault(r["task_id"],r["starter_sha256"])==r["starter_sha256"],"Starter differs across sides/repeats")
        equal=r["solution_sha256"]==r["starter_sha256"]
        need(equal==expected[keys(r)]["unchanged_starter"],"Unchanged-starter flag mismatch")
        need(not equal or expected[keys(r)]["reward"]==0,"Unchanged starter scored nonzero")
        unchanged+=equal
    need(unchanged==aggregate["diagnostics"]["all"]["unchanged_starter_trials"]==6,"Wrong unchanged count")
    inv=audit["invalid_replaced_attempts"];seen=set();reason=collections.Counter();requests=0
    for r in inv:
        need(set(r)=={"task_id","repeat","side","attempt","reason_category","accounted_http_requests"} and keys(r) in expected and type(r["attempt"]) is int and r["attempt"]>0 and type(r["accounted_http_requests"]) is int and r["accounted_http_requests"]>=0,"Invalid replaced attempt schema")
        k=keys(r)+(r["attempt"],);need(k not in seen,"Duplicate invalid attempt");seen.add(k);reason[r["reason_category"]]+=1;requests+=r["accounted_http_requests"]
    counts=aggregate["attempt_audit"]
    need(len(inv)==counts["invalid_attempts"]==14 and requests==counts["invalid_attempt_requested_calls"]==58 and dict(reason)==counts["invalid_reason_counts"],"Invalid attempt totals mismatch")
    timeout=[{**{k:r[k] for k in ("task_id","repeat","side")},"valid_reward":r["reward"],"exception":"AgentTimeoutError"} for r in rows if r["scored_agent_exception"]=="AgentTimeoutError"]
    need(timeout==audit["separate_scored_agent_timeouts"] and len(timeout)==3 and all(r["side"]=="harbor" for r in timeout),"Scored timeout list mismatch")
    strata=plan["fallback_strata"]
    flagged=set(strata["documented_contradiction"]["ordered_pool"])|set(strata["documented_under_specification"]["ordered_pool"])
    need(len(flagged)==26,"Frozen caveat set changed")
    rates={}
    for name,select in (("documented_contradiction_or_under_specification",lambda r:r["task_id"] in flagged),("other_verified_tasks",lambda r:r["task_id"] not in flagged)):
        rr=[r for r in rows if select(r)]
        rates[name]={"tasks":len({r["task_id"] for r in rr}),"valid_trials":len(rr),"passes":sum(r["reward"] for r in rr),"by_side":{s:{"valid_trials":sum(r["side"]==s for r in rr),"passes":sum(r["reward"] for r in rr if r["side"]==s)} for s in ("original","harbor")}}
    need(rates==audit["descriptive_caveat_stratum_rates"],"Caveat aggregate mismatch")
    return {"valid_trials":len(ids),"unique_trial_ids":len(ids),"unchanged_starters":unchanged,"invalid_replaced_attempts":len(inv),"invalid_attempt_http_requests":requests,"separate_scored_agent_timeouts":len(timeout),"descriptive_caveat_stratum_rates":rates}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("scores","aggregate","plan","audit"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args();read=lambda path:json.loads(path.read_text(encoding="utf-8"))
    audit=read(a.audit);aggregate=read(a.aggregate)
    need(hashlib.sha256(a.scores.read_bytes()).hexdigest()==audit["derived_score_table_sha256"]==aggregate["derived_score_table"]["sha256"],"Frozen score table SHA mismatch")
    print(json.dumps(check(read(a.scores),aggregate,read(a.plan),audit),indent=2))
if __name__=="__main__":main()
