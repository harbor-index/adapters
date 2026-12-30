# Reviewing an adapter PR

Thanks for taking the time to review an adapter! We rely on community reviewers to maintain the quality of our benchmark adapters.

If you’re looking for a PR to review, [these adapters still need reviewers](https://github.com/search?q=repo%3Aharbor-index%2Fadapters+repo%3Aharbor-framework%2Fadapters+is%3Apr+is%3Aopen+draft%3Afalse+label%3A%221+reviewer+needed%22%2C%222+reviewers+needed%22%2C%223+reviewers+needed%22&type=pullrequests).

Each adapter PR needs approval from three community reviewers before it goes to the core team for final review. As a reviewer, you’re expected to go through all four steps below and form your own judgment about the adapter. If the contributor hasn’t run parity yet, you can start with the first three steps and come back to the results later.

Before you start, take a look at what the bot and other reviewers have already checked. The PR may have changed since their reviews. You’re welcome to independently verify their findings and share what you found in the same thread.

## Step 1. Read the bot report and the discussion

If the PR failed structural validation, let the contributor know what’s missing and ask them to fix it. If the bot report is missing or out of date, ask someone with access to run `/review-adapter`.

Read the report and coverage table. Which commit and files did the bot check? Follow each finding back to the code. If the contributor has already pushed a fix, check whether it works on the latest commit. If a finding doesn’t apply, explain why in the thread.

## Step 2. Compare the adapter with upstream

Read the adapter README and the task instructions. Start with the upstream commit the contributor pinned. Pick a task and follow it on both sides, from generation through agent execution to grading. If the original benchmark grades some tasks by exact match and sends others to a judge, try one of each.

- **Task setup.** Does the task ID map to the right split, prompt, input files and starting state? Compare the tools, time or turn limits and what the agent has to submit. Can it do the same work with the same information? If the original benchmark keeps answers or tests private, make sure the agent can’t see them in Harbor either.
- **Environment.** Inspect the generated task and its startup code. Are the files, dependencies and services available where the agent expects them? If the adapter simulates a service, follow one interaction the task depends on.
- **Verifier.** Check which files and state reach the grader. Compare the grading criteria, weights and partial credit with the upstream rubric. Can the agent get credit without doing the task? If a judge times out and Harbor records a zero, a failed run looks like a wrong answer. Can you tell from the trial record whether the answer earned zero or grading never finished?
- **Readability.** Could someone new to the benchmark understand what the adapter changes and reproduce a result from the README and the linked instructions?

## Step 3. Generate tasks and run the oracle

Check out the commit you’re reviewing. Use the command in the README to generate your selected tasks in an empty directory. If the files differ from the uploaded dataset, check whether the contributor generated it with an older commit.

Run the oracle solution on those tasks with the latest stable Harbor CLI. A grader that gives every answer full credit would pass this check too, so try a wrong answer on one of the same tasks. Keep the format the same and change one thing the original grader would penalize. Does the score drop by the amount you expected?

Record the dataset size, the task IDs and why you picked them. Keep enough of the run logs for someone else to reproduce what you saw.

## Step 4. Review the parity experiment

The contributor confirms the plan with the core team before requesting an API key. Read the parity notes and the run logs linked in the PR. Did the contributor use the same tasks, agent and model in Harbor and in the original benchmark? Look for at least three runs on each side unless the core team agreed to an exception.

Did the two sides grade submissions and count retries the same way? Check the scores in the README against the raw results. If there’s a gap, pick a task the agent solved on one side but missed on the other. Compare the inputs, submissions and grades.

If only the grader changed, ask whether the contributor can regrade the saved submissions. If the change affected what the agent saw or could do, ask for a rerun of the affected tasks.

## Leaving feedback

Give the contributor a task ID or a small example. Explain what happens upstream, what you saw in Harbor and what would show that the fix worked. If you’re following up on a fix, a short reply in the same thread is often enough. Quote at most two short lines. For anything longer, use a permanent link to the original and summarize the relevant point.

An agent can help you locate upstream code, summarize a diff or trace an artifact. If you use AI, say how you used it. Open the relevant files yourself, check what the adapter does and explain your findings in your own words. The contributor should be able to understand your comment on the first read.

**Don’t rely on AI to do the review for you.** Posting unverified findings or long AI-generated summaries of the bot report and earlier reviews is not allowed. AI-generated spam won’t count as a contribution.

Repeated spam, duplicate comments or low-quality reviews may affect your eligibility for co-authorship. The core team may hide or remove comments or restrict a reviewer’s access to the repository.

## When should I approve?

Approve once you’ve completed all four steps and checked that the results in the README still apply to the latest commit. If you need a fix or another run, say what’s missing. If a problem also exists upstream, ask the core team whether to make an exception.
