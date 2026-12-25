# Reviewing an adapter PR

Start with one upstream task. Could someone run it in Harbor with the same inputs and get graded by the same rules as upstream? Once you and the author agree on the parity experiment, the author will run it. Everyone reviewing the PR should read the task instructions, adapter README, parity notes, and linked reproduction instructions.

Track each incoming PR, including WIPs, in the review tracker. Record the PR, benchmark, stage, reviewers, reviewed commit, evidence links, and who owns the next action. Update the row when the PR changes hands.

Before posting, read the existing discussion. If someone has already raised the same issue, reply there with any new evidence or a correction. If you verified a fix, say which commit you checked and what changed. Keep the example short and explain how it affects the result.

**Long quotes must be linked.** Quote at most two short lines in a review or reply. For anything longer, link directly to the original comment, code at the reviewed commit, or run log and summarize the relevant point in your own words.

**AI-assisted review comments must be easy to understand on the first read.** If you use AI to draft a comment, say how you used it. Before posting, verify each finding and make sure you can explain it yourself. Cut boilerplate and repetition. Rewrite vague or jargon-heavy passages so the author can tell what you found, why it matters, and what to do next.

For examples, common questions and a short checklist, see the optional [review comment skill](../skills/write-review-comment/SKILL.md).

## 1. Check structural validation and read the bot report

Start the code review once structural validation passes. If the report is missing or out of date, ask someone with access to run `/review-adapter`. Read the report and coverage table, including which revision and files the bot checked. A pre-parity review can identify changes the author should make before spending time on an experiment. A post-parity review should also cover the results and artifacts in step 5. Follow each finding back to the code. Check the author's fix or explain in the thread why the finding does not apply.

If validation fails, let the author know which files are missing or formatted incorrectly and ask for another check after the fix. If only the parity results are missing, you can start steps 2 and 3 and help the author plan the experiment. Keep parity open in the tracker until you have reviewed the results on the final revision.

## 2. Compare the adapter with upstream

Start with the adapter README. How many upstream tasks does the adapter include, and why were any left out? Look for changes to the prompts, tools, or environment and the author’s explanation of how they might affect the result. If you have to guess how a task works, ask the author to clarify it here.

Use the bot’s coverage table to choose a generated task and follow it back to the upstream commit the author pinned. Compare how the task is set up on both sides, how the agent runs it, and how its submission is graded. If the bot skipped a path or flagged a difference, check a task that takes that path.

- **Task setup.** Start with an upstream task ID. Does it map to the right split, prompt, input files, and starting state? Compare the tools, turn or time limits, and what the agent has to submit. Can it do the same work with the same information? Check that reference answers and grading inputs stay private where upstream keeps them private.
- **Agent and oracle.** Follow one agent run. What reaches the grader when the agent finishes? What happens if it stops early or fails? Then check what `solution/solve.sh` does, if the task has one. If upstream uses its script to generate a conversation and Harbor uses a separate agent for that, follow the agent instead. Does it use the same inputs and stopping rules, and does the verifier receive the same kind of submission?
- **Environment.** Inspect the generated task and its startup code. Are the files, dependencies, and services available where the agent expects them? If the adapter simulates a service, follow one interaction the task depends on. For example, if upstream asks the agent to retry a failed request, does the simulated service return the same error and enforce the same wait? A change such as isolating a task that has unrestricted network access upstream can make sense. Can the agent still reach everything it needs? Ask the author to explain the change and any effect on the comparison in the README.
- **Verifier.** Follow the agent's submission into the grading program. Compare the criteria, weights, partial credit, and failure handling with the upstream rubric. Where upstream distinguishes a wrong answer from a judge or service outage, check both cases. Can you tell from the trial record whether the answer earned zero or grading never finished? If the bot flags a way to earn credit without doing the task, check whether the agent actually has the access the finding assumes. Also look for grading inputs or rewards the bot may have missed.
- **Separate verifier.** New tasks should use a separate verifier on the [latest stable Harbor release](https://github.com/harbor-framework/harbor/releases/latest). Check which files and state actually reach the grader. If scoring depends on live state, ask how the adapter preserves it and agree on any exception with a maintainer.
- **Readability.** Read the instructions and README as someone running the adapter for the first time. Can you find the command to run, the dataset revision and changes from upstream, and which tasks, agents, and judges each result covers? For example, if the oracle ran on a subset, can you tell from the results table how many tasks it covered out of the full dataset?

An agent can help you locate upstream code, summarize a diff, explain how the code works, or trace an artifact back to its source. Open the relevant files yourself and check what the adapter does. If something looks wrong in the task setup, environment, or grading, give the author a task ID or a small example. Explain in your own words what upstream does in that case, what you saw in Harbor, and what result would show the fix worked.

## 3. Generate tasks and run the oracle

Do the generated task IDs and file contents match the pinned dataset PR or registry revision? If CI compared the full dataset, check that it used the commits under review and look through the diff for missing, extra, or changed files. If you still need a comparison for those commits, you can ask the author for the diff or run the comparison yourself. If there’s no dataset revision to compare yet, leave that check open.

If the author generated the uploaded dataset with an older adapter commit, check where that commit is documented and whether the changes since then explain the diff. If the reviewed commit generates the right tasks, ask the author to refresh the outdated dataset. If you see the same problem in a freshly generated task, fix the adapter first.

For your own sanity check, use the author’s documented command to generate **one to five tasks** from the reviewed commit in an empty directory. Run the reference solution on those tasks with the latest stable Harbor CLI. Pick a typical task and, if the benchmark has one, a task that uses a different grader or takes a path the bot flagged. On one of those same tasks, also try a known wrong answer. Do both scores make sense under the upstream rubric? Record the total dataset size, the task IDs, and why you picked them.

Inspect each trial’s reward and errors against its expected score, including any benchmark-specific [oracle exceptions](adapters.mdx#broken-oracles-in-the-original-benchmark). Record the command, revisions, Harbor version, expected and observed scores, terminal screenshot, and raw job logs.

For coverage beyond your sample, check the [author’s oracle evidence](adapters.mdx#after-oracle-passes) and the CI summary when available. How many tasks were graded, and which judge was used? Label any subset or upstream exception next to the score. If a run stopped early, record how many tasks went ungraded. Ask for any missing evidence before signing off.

## 4. Agree on scope, then have the author run parity

If a reference answer gets a lower score than you expected, note the task ID and both scores. If the problem is in the adapter, fix it and rerun the affected tasks. If a reference solution is already broken upstream or an external limitation remains, discuss it with a maintainer. Agree on which tasks the adapter supports, which will be included in parity, and how the README will explain any exclusions.

Before the author runs parity, agree in the PR on the task IDs or sampling seed, upstream and Harbor revisions, agent, model, prompts, tools, judge, repetitions, budget, and metric. Apply the same settings on both sides. If failed attempts or retries come up during the run, agree with the author on how to count them, keep the original attempts, and use the same rule on both sides. If the author also tries a CLI agent such as Codex only on Harbor, give that result its own row. A comparison with upstream needs a run of the same agent there.

After the run, the author should link the evidence in the adapter PR.

- **Hugging Face.** Upload the run config, upstream and Harbor run outputs, oracle outputs, and per-run result JSONs in the [documented directory layout](adapters.mdx#step-7-upload-parity-results). Keep the original submissions, agent execution logs, and per-task grades so a reviewer can follow one result end to end. Open or update a dataset PR on [harborframework/parity-experiments](https://huggingface.co/datasets/harborframework/parity-experiments). If the full logs or submissions live in the author's fork, include a link to that exact revision in the dataset PR.
- **Adapter PR.** Under `src/<adapter-name>/`, record benchmark and coverage metadata in `adapter_metadata.json`. Put experiment settings, raw run scores, metrics, and the Hugging Face PR URL (`parity_pr`) in `parity_experiment.json`. Summarize both sides in the README table and link the dataset and parity PRs. See the [results schema](adapters.mdx#step-6-record-parity-results).

## 5. Verify the reported scores

Open the artifacts for both sides and match task IDs, attempts, and denominators to the agreed scope. Verify the README and JSON numbers against the raw run scores. Check the mean, sample standard error (SEM), and whether the two run-score ranges overlap. You can use an agent to recompute a run's score from its individual task records, especially if a total or denominator looks wrong. Investigate material gaps using the [parity diagnostics](../skills/review-adapter/references/parity-diagnostics.md).

Matched parity requires at least two runs per side, preferably three or more. If only one run is available, for example from an upstream paper or a pilot, label it with its score and “SEM unavailable.” Ask for the remaining runs before signing off on parity.

If the author changes the verifier after parity has run, first check whether the agent saw the same task and whether the saved submissions contain everything the updated verifier needs. If only grading changed and you have what you need, you can regrade the saved submissions and update the results. If the prompt, tools, or agent-visible environment changed, or a required piece of state was lost, rerun the affected tasks with the agent.

## 6. Final review and merge

Once three distinct community reviewers have approved and there are no outstanding requests for changes, a core reviewer should make the final call. See the [review labels](../REVIEW_LABELS.md) for how approvals are counted.

Check which commits the approvals and runs cover. If the author has pushed changes since then, follow the diff and revisit the affected checks. A README typo alone shouldn’t require another run.

- **Does the adapter do what upstream asks?** Pick a representative task and compare its setup and grading with upstream. Revisit any discrepancy reviewers flagged and check the fix or agreed scope. Confirm that structural validation passed and each bot and human finding has been addressed, including any way the agent could receive credit without completing the task.
- **Did the reference answer and the wrong answer get the scores you expected?** Open the trial records for a reference answer and a known wrong answer. Compare expected and observed scores. Check the dataset revision, the number of tasks run, and the IDs and explanations for any exceptions.
- **Do the parity numbers support this scope?** Open the linked artifacts and compare the upstream and Harbor scores side by side for each reported group. Check the agent and judge, task counts, repetitions, and treatment of retries. Confirm that the results apply to the revision being merged.
- **Is the dataset PR ready to publish?** After parity passes, open the latest `harbor-datasets` PR commit. If it and the adapter commit still match the ones from step 3, reuse that comparison. Otherwise, compare the final task IDs and files again. Check the task digests in `dataset.toml` and make sure its parity summary uses the scores you just reviewed. Ask for a fresh export if the files are stale. If task behavior changed, revisit step 5. Record both commits and the outcome in the tracker.
- **Would someone new to the benchmark know how to run it?** Read the task instructions, README, parity table, and linked run instructions yourself. Can you find the command to reproduce a result and tell which tasks and settings it covers? Ask for an edit if the reader has to piece that together from the review thread.

Approve when the evidence supports the documented scope. If a fix, run, or clarification is still needed, leave a short comment naming it and who should follow up. Record the decision and commit in the tracker. If a later commit changes a prompt, environment, or grading rule, revisit the affected checks before merge.
