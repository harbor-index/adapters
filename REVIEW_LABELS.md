# Adapter review labels

Only open, non-draft PRs containing Ready for Review (case-insensitive) without
a standalone WIP qualify. Other open PRs lose the managed labels.

Show the exact number of distinct non-core reviewers and progress toward three
approvals. Exclude the author, bots, pending reviews, conversation comments and
XiangningLin, audreina17 and crystalxyz. Submitted comments and dismissed
reviews count for participation only. Any three distinct current ordinary approvals
qualify, regardless of submission order. Follow-up comments preserve decisions.

Outstanding change requests override final review. A pending re-request for
every blocker switches the label to waiting for re-review. Ordinary replies do
not clear requests. Final sign-off requires a core approval after the third
qualifying approval. Additional approvals leave the progress at 3/3.

Show the remaining reviewer slots until three distinct non-core reviewers have
submitted reviews. At three or more, show "no more reviewers needed" even if
approvals are outstanding. Existing reviewers should follow up.

## Operation and installation

Merge the script and both workflows into the default branch of each repository.
The merge triggers an initial sweep of open PRs.
The workflow creates any missing labels without changing existing label colors/descriptions.
Conversation comments on PRs trigger a refresh directly. PR updates, submitted reviews
and inline comments or replies use a no-permission notification workflow. The default
branch refreshes on workflow_run requested and completed, without reading artifacts
or running PR code. A request can trigger a refresh before the notification job finishes.
Fork approval policies can delay or suppress events. Comments and replies do not
add reviewers on their own. Only submitted PR reviews are counted. A ten-minute scheduled sweep repairs missed events.
GitHub schedules can be delayed, so this is eventual synchronization, not real-time.

The writer fetches all open PRs and all review pages and recomputes state from the API.
It runs only default-branch code, never checks out or executes PR code, and never consumes
PR-produced artifacts. It needs only the built-in GITHUB_TOKEN, with contents read and pull-requests and issues write. No personal token or external secrets are needed for labels.
Unrelated labels, comments, reviewers, branch protections and existing review-bot workflows
are left alone. Runs serialize per repository. Close a PR and it is skipped by later sweeps.

The existing Google Sheet remains a separate output. GitHub Actions does not access it.
Install the separately maintained Code.gs in that spreadsheet for automatic reviewer/status
updates every ten minutes. Reviewer entries there must use the same submitted-review rule.
A table entry never creates a GitHub review or label.

Test locally with Node.js 24+: `node --test tests/review-labels.test.cjs`.

## Public dashboard data

The review dashboard reads latest.json from the review-data branch. An hourly
workflow reads public PR metadata from both adapters repositories using the
built-in GitHub token. It never checks out a contributor branch. Only the main
branch runs the collector. Review text is used transiently to flag short
acknowledgements and is never exported. Core reviewers are tracked separately.

daily/YYYY-MM-DD.json holds the last successful sample that Pacific day. The
first two samples are from Dec 17 and 18, 2026. Missing dates are unknown.
Run Review dashboard snapshots manually to retry. An API failure leaves the
last published snapshot intact. Test with python3 -m unittest discover -s
.github/scripts -p test_review_snapshot.py from the repository root.

The dashboard flags open WIP or draft PRs as Stale after more than 14 days
without a commit, author conversation comment, submitted author review or
stage change. It does not change ownership or send reminders. The dashboard
compares the latest successful snapshot time with the last observed progress.

The collector publishes critical.csv and the same records in latest.json.
BenchPool supplies priority and adapter links. Title matches exclude existing
work from the unassigned list. Related subsets and closed work require
manual scope checks. Keep CSV columns in order for the Adapter List import.
