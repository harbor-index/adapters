---
name: write-review-comment
description: Draft or lightly edit an adapter PR comment or reply from a reviewer's findings. Use for author-facing wording, examples, and a pre-posting check. Leave technical review and merge decisions to the reviewer.
---

# Write a review comment

Read the [reviewer guide](../../docs/reviewer-guide.md) and the relevant thread. Work from the reviewer's evidence. If a fact is missing, ask the reviewer or frame it as a question. Never turn a bot's suspicion into a claim that someone reproduced a bug.

## What does the author need to know?

Start with the part of the task that matters. Give one example of what happens, why it affects the result, and what would settle the question. Preserve the reviewer's tone and level of certainty. If they asked for a light edit, keep their structure and leave clear sentences alone.

- Reply in the existing thread when the author has already started fixing the issue. Give credit for the part that works. Drop requests the latest commit already addressed.
- State a requirement directly. If there are several reasonable fixes, explain the outcome you need and let the author choose. For expensive reruns, suggest a smaller check if it can answer the question.
- Link to the exact commit, task, run or comment. Quote at most two short lines. Leave out the play-by-play of the review. Keep limitations that change what the author can conclude.

## Does it sound like a reply to this author?

Read the last message and answer it in the first sentence. If you asked for a fix, say whether it worked. Name the file or task you checked and keep any limit on what you tested. If the thread already explains why it matters, you can stop there.

If the draft still sounds like a test report or could fit any PR, use [How to make a comment more specific](references/plain-language.md). Skip this pass when the reply is already clear.

## Example edits

These examples assume the reviewer has checked the facts. Adapt the wording and add a truthful disclosure about the help you provided.

**A score of zero can hide an outage**

Before — “Please ensure robust error handling throughout the evaluation pipeline.”

After — “On `case-7`, the judge timed out and the verifier wrote a zero. That brings down the average even though the report was never graded. Could you mark the trial as unscored and keep zero for answers the judge actually rejected?”

**When the author has already paid for a run**

Before — “Please rerun parity with the updated verifier to ensure alignment.”

After — “Do you still have the reports from the first run? If the grading script was the only change, could you regrade one saved report on both sides first? That would tell us whether we can reuse the rest.”

**Following up on a fix**

Before — “I reran `case-7` after your fix and confirmed that the separate verifier now picks up `output.md`. I haven’t run the full benchmark. The previous concern about the report reaching the grader appears to be addressed.”

After — “Thanks, that fixed it! I reran just `case-7` and the separate verifier picked up `output.md` this time.”

## Common questions

**What if the bot already flagged it?** Add a concrete example or a correction in that thread. Skip a second comment that only repeats the bot.

**How should I disclose AI assistance?** Describe what actually happened in one short sentence. For example, “I used AI to shorten this comment.” If AI also compared the logs or drafted the finding, say so. Never claim the reviewer verified something on their behalf.

**What if the author just needs a yes or no?** Answer first. Include the scope if the decision covers only a pilot or a subset.

## Before posting

- Can the reviewer explain and verify every claim? Keep any open question separate from confirmed behavior.
- Can the author tell on the first read what changed, why it matters and whether they need to do anything?
- Are the links accurate, the numbers unchanged and the AI disclosure specific to this draft?

Return the draft for the reviewer to read. Only post with explicit authorization.
