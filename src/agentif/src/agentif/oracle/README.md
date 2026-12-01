# Oracle replies

AgentIF ships no reference replies, so the oracle is built here: `responses.json` maps a task id
to a reply written to genuinely satisfy every constraint of that instruction, plus a short
`basis` and the `checks` that validated it. `solve.sh` writes the reply to
`/workspace/response.txt`; tasks without an entry have a `solve.sh` that exits 1 with an
explanation, so a missing oracle can never pass silently.

Rules for adding replies:

- Satisfy the intended constraint. Do not steer a reply so that a conditional constraint becomes
  "not applicable" (upstream excludes those from scoring) just to avoid judging it.
- Do not edit upstream constraints, checkers or judge prompts to make a reply pass.
- Code-only tasks are validated deterministically by the verifier. Tasks with LLM-judged
  constraints need the real judge (`gpt-5.6-luna`, temperature 1), which is stochastic; record
  the passes observed over repeated judge runs and keep that evidence separate from model
  scores.

Current coverage: 4 of 707 tasks (all code-only). Building the rest needs paid judge calls and is
waiting on approval.
