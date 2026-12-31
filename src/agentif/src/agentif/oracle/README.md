# Oracle replies

AgentIF ships no reference replies, so the oracle is built here: `responses.json` maps a task id
to a reply written to genuinely satisfy every constraint of that instruction, plus a short
`basis` and the `checks` that validated it. `solve.sh` writes the reply to
`/workspace/response.txt`. A task without an entry gets a `solve.sh` that explains why, creates
`/workspace/agentif-oracle-missing` and exits 1. Harbor grades a non-zero oracle exit with a valid
reward, and 11 routing tasks (`agentif-158` … `-168`) accept the empty reply, so the exit code
alone is not enough. The marker is a declared artifact, the verifier refuses to score a trial that
has it (`oracle_missing`, no reward), and `agentif-aggregate` reports it as an invalid trial. An
agent's own empty reply is unaffected and still scores like upstream.

Rules for adding replies:

- Satisfy the intended constraint. Do not steer a reply so that a conditional constraint becomes
  "not applicable" (upstream excludes those from scoring) just to avoid judging it.
- Do not edit upstream constraints, checkers or judge prompts to make a reply pass.
- Code-only tasks are validated deterministically by the verifier. Tasks with LLM-judged
  constraints need the real judge (`gpt-5.6-luna`, temperature 1), which is stochastic; record
  the passes observed over repeated judge runs and keep that evidence separate from model
  scores.

Current coverage: 66 of 707 tasks, i.e. every code-checked instruction. The first 4 were written
by hand; the other 62 come from `build_code_only.py`, which keeps every reply in one reviewable
place (hand-written text for routing, health and architecture replies; computed answers for the
tour planner and tic-tac-toe). All 66 pass the real verifier, and Harbor's oracle scored 66/66
on them in Docker. The public PR head (`d2a14c0`) had 4 (`agentif-160`, `-225`, `-381`, `-401`);
the other 62 were added locally and are checked by the same tests. The 641 tasks with LLM-judged
constraints still need replies, and validating those needs the paid judge, which is waiting on
approval.

Data notes found while building the tic-tac-toe replies (20 + 2 hand-written): in `agentif-385`,
`-391`, `-393`, `-397` and `-400` the board given to the player already contains a completed line
(the game is over), so any listed valid move is a legal reply and the oracle uses the first one.
Of the other 15, the search finds a winning move in 9, a draw at best in 4, and in 2 every listed
move loses against perfect play. AgentIF checks only the reply format and that the move is listed,
not the quality of play. Each choice is recorded in `basis`.
