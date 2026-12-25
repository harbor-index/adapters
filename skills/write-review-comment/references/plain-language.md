# How to make a comment more specific

Pick the problem you see in the draft. Keep the reviewer’s own wording wherever it already works.

## The author has to guess what went wrong

Find the verb hiding in a phrase like “output validation failure.” Who read which file? What happened next? Use the names from the code so the author can find the same path.

> The verifier reads `answer.txt`, but the agent writes `answer.json`. Could you make them use the same filename?

Use that wording only if you checked both paths. If you only saw a missing file in a log, ask where the agent wrote its answer.

## A suggestion sounds like a requirement

Say what the author needs to fix. If the implementation is up to them, leave it open. Mark a purely optional suggestion as a nit.

> The README says all 50 tasks passed. I count 48 passes and two timeouts in the log. Could you list the timeouts separately?

> nit: Could you put the command next to the results table? I had to look in the appendix to find it.

## The draft repeats the thread

Read the author’s last question. If they asked whether a fix worked, give the result and the scope of the check. If you only read the diff, say so. Keep a commit link when the author has pushed more changes since your check.

> The new path looks right to me. I only checked the diff, so I can’t confirm the verifier can read the file at runtime.

If someone already reported the same issue, add only what you learned. An independent run on a different environment can help. A second summary of the first report can usually go.

## The shorter version sounds more certain

Compare the rewrite with the evidence. Keep task IDs, counts, units, versions and conditions that affect the conclusion. A timeout on one task tells you what happened on that task. It doesn’t tell you how often the judge times out.

Keep each GitHub paragraph on one line. Link to long logs and quote at most two short lines. Keep the AI disclosure accurate, even after a light edit.
