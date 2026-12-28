# Workspace-Bench → Harbor Adapter

## Overview

Workspace-Bench tests whether an agent can do real office work inside a large file workspace. Each task drops the agent into one persona's workspace (hundreds to thousands of real office files) and asks for deliverables, which an agent judge then checks against a rubric.

- **Source:** 388 tasks in English and the same 388 in Chinese (776 in all), across 5 personas: Logistics Manager, Operations Manager, Backend Developer, Product Manager and Researcher.
- **This adapter:** 708 tasks (339 English, 369 Chinese). 68 are excluded (see [Notes & Caveats](#notes--caveats)): 53 on 2026-11-20, when the oracle runs showed that an answer built from the task's inputs fails at least one rubric point (a few passed in a single, lenient grading), and 15 on 2026-12-16, because none of the input files the judge grades against is in the agent's workspace. Audits of the oracle answers found at least 247 kept tasks that fail the first test (a lower bound): there the oracle passes only by writing a rubric value the inputs lack or contradict, or by marking it as an assumption. They are kept for the reviewers to decide, not excluded under the same rule; [`oracle_disclosure.md`](oracle_disclosure.md) lists them. Another 11 kept tasks are affected by inputs that differ between the judge's copy and the agent's workspace: 5 lose rubric points, in en-055 a rubric point contradicts the agent's copy, and 5 have a broken judge copy; [`input_mismatches.json`](input_mismatches.json) lists them with every other mismatch.
- **Rubrics:** 13,480 rubric points across the 708 tasks, 6 to 30 per task (median 20).
- **Data:** task data from Hugging Face `Workspace-Bench/Workspace-Bench` at revision `3491f9e`, workspaces from `Workspace-Bench/Workspace-Bench-Workspaces` at `e245d63` (both Apache-2.0), upstream code at `3fbd0f1` (MIT).
- **Main change for agents:** none in the prompt. The agent gets upstream's own instruction text, with the work folder at `/app` and outputs going to `/app/model_output`.

## What is Workspace-Bench?

Workspace-Bench 1.0 is a benchmark from OpenDataBox ([paper](https://arxiv.org/abs/2605.03596), [site](https://workspace-bench.github.io/), [code](https://github.com/OpenDataBox/Workspace-Bench)) for agents working on tasks with large-scale file dependencies. A task might ask for a manual built from four host scripts, a reconciliation workbook from a quarter of expense files, or a literature review from a folder of papers. The deliverables are docx, xlsx, pptx, pdf, md, csv and other files. Grading is agent-as-a-judge: `agent_as_a_judge.py` starts a Claude Code session that opens the inputs, the outputs and the agent's trace, and checks each rubric point. The score is the share of rubric points passed. Workspace-Bench Lite is upstream's 100-task representative subset.

## Adapter Features

- **Pinned sources.** Task data, workspaces and upstream code are all pinned (revisions above).
- **Workspace fetched efficiently.** The image build reads only the persona's part of the 18.7 GB workspace zip, in a few large HTTP range requests (at most 512 MB each), and checks every file against the zip's CRC-32. One request per file would be about 14,500 requests for the Researcher, over Hugging Face's anonymous limit. A dropped request resumes at the file in progress, and a 429 waits for the reset time Hugging Face sends.
- **Office tools in the image.** `node:24-bookworm-slim` (pinned by digest) with LibreOffice and the Python and Node office libraries, at pinned versions. Claude Code gets upstream's four office skills (docx, pdf, pptx, xlsx), as in upstream.
- **Upstream's grading, unchanged** (`tests/grade.py`):
  - a collect hook runs upstream's own output collector in the agent container, which also picks up outputs saved outside `model_output`;
  - the judge is upstream's `agent_as_a_judge.py` with its prompt unchanged, model `claude-sonnet-5-5` by default (`JUDGE_MODEL`), 3 retries as in upstream's pipeline, called on the one case (its `evaluate_task`);
  - Claude Code's log becomes the judge's trace in the shape upstream's Claude Code runner writes, tool outputs included as raw content, so the judge sees what upstream's does: the agent's messages and commands, but not the commands' output (upstream's trace snapshot keeps an output only if it is a dict);
  - the reward is rubric points passed / total.
- **Two judge patches**, used on both sides of parity: the judge's view of the files is a copy instead of symlinks (Claude Code's Glob doesn't follow symlinked folders, so correct outputs were scoring 0), and optional Claude subscription auth.
- **Grading in a separate container.** The verifier runs with `environment_mode = "separate"`, so nothing the agent does can touch the judge. The rubrics never enter the agent's container. The expected output names don't either while the agent works: they arrive only in the collect hook's command, which runs there after the agent has finished.
- **Parity subset.** `--split parity` generates the 50 tasks used for parity.

## Generated Task Structure

```
workspacebench/
├── en-100/
│   ├── task.toml                 # 2 CPUs, 8 GB RAM, 12 GB storage; 2000 s agent / 5700 s verifier timeouts
│   ├── instruction.md            # Upstream's prompt for this task, work folder /app
│   ├── environment/
│   │   ├── Dockerfile            # Image with the persona's workspace unpacked into /app
│   │   ├── fetch_workspace.py    # Range-request workspace fetch with CRC checks
│   │   ├── collect_outputs.py    # Collect hook: upstream's output collector
│   │   ├── judge-copy-view.patch
│   │   ├── judge-subscription-auth.patch
│   │   ├── pip-constraints.txt
│   │   └── office-runtime.package*.json
│   ├── solution/
│   │   ├── solve.sh              # Copies the oracle's files to /app/model_output
│   │   └── output/               # Oracle files (empty unless generated with --oracle-dir)
│   └── tests/
│       ├── test.sh               # Runs grade.py
│       ├── grade.py              # Builds the case and runs upstream's judge
│       ├── instruction.md
│       └── task/                 # metadata.json (rubrics) and the input files, for the judge only
```

Adapter code layout:

```
src/workspacebench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── input_mismatches.json         # Judge inputs that aren't the same file in the agent's workspace, per task
├── oracle_disclosure.md          # Tasks where the oracle writes values the inputs lack
├── pyproject.toml
├── run_workspacebench.yaml       # Oracle job config
├── workspacebench_parity.yaml    # Harbor side of the parity experiment
├── scripts/                      # oracle_tools.py and oracle_prompts/: how the oracle files were built
├── tests/                        # adapter, grading, exclusion, metadata and workspace-fetch tests
└── src/workspacebench/
    ├── adapter.py                # Download, filter, name and render tasks; exclusions; parity split
    ├── excluded_tasks.json       # The 68 excluded tasks, each with its reason
    ├── main.py                   # CLI
    ├── prompt.py                 # Upstream's prompt wrapping
    └── task-template/            # task.toml, instruction.md, environment/, solution/, tests/
```

## Run Evaluation / Harness

Once the dataset is published to the Harbor registry ([harbor-datasets PR #69](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/69) is pending), it can be run by name with `harbor run -d workspacebench/workspacebench`. Until then, generate the tasks locally (see [Usage](#usage-create-task-directories)) and run them from the repository root.

The verifier needs judge credentials: `ANTHROPIC_API_KEY` (and optionally `ANTHROPIC_BASE_URL`), or `CLAUDE_CODE_OAUTH_TOKEN` for a Claude subscription when no API key is set. `JUDGE_MODEL` defaults to `claude-sonnet-5-5`. Every oracle and parity run used `CLAUDE_CODE_OAUTH_TOKEN`; the API-key path is upstream's own and unchanged, but no recorded run used it.

The judge's container can reach only `api.anthropic.com` (`network_mode = "allowlist"` under `[verifier]`); the agent's network is unchanged. If `ANTHROPIC_BASE_URL` points at another host, add `--allow-verifier-host <host>` to `harbor run`. The environment provider has to enforce the allowlist. Going by Harbor 0.26.0's code, Harbor checks that only when it starts the judge's container, after the agent has run, so on a provider that can't, every trial would end in a verifier error after the agent's work, and `harbor jobs regrade` could grade those trials again on one that can. The allowlist was tested only with Docker on OrbStack, so run one task first anywhere else (see [Troubleshooting](#troubleshooting)).

```bash
# Oracle on the full dataset (default job config)
harbor run -c src/workspacebench/run_workspacebench.yaml

# Any Harbor agent on a locally generated dataset
harbor run -p datasets/workspacebench -a claude-code -m claude-haiku-4-5 --ak version=2.1.311

# One task
harbor run -p datasets/workspacebench -i en-388 -a claude-code -m claude-haiku-4-5

# Resume a job
harbor job resume -p /path/to/jobs/directory
```

Results go to `jobs/` by default. The oracle only works on tasks generated with `--oracle-dir`.

## Usage: Create Task Directories

```bash
cd src/workspacebench
uv run workspacebench --output-dir ../../datasets/workspacebench

# With oracle files, so the oracle agent can run. The published oracle files are each task's
# solution/output/ in the dataset PR; copy <dataset>/<task>/solution/output/ to
# /path/to/oracle-outputs/<task>/ to use them here.
uv run workspacebench --output-dir ../../datasets/workspacebench --oracle-dir /path/to/oracle-outputs

# Only the 50-task parity subset
uv run workspacebench --split parity --output-dir ../../datasets/workspacebench-parity
```

Available flags:
- `--output-dir`: directory to write generated tasks
- `--split`: `full` (default, all 708 tasks) or `parity` (the 50-task parity subset)
- `--languages`: `en`, `cn` or both (default both)
- `--task-ids`: only these tasks (names like `en-388`)
- `--limit`: only the first N tasks
- `--overwrite`: overwrite existing tasks
- `--oracle-dir`: directory of oracle files, one folder per task name (e.g. `<dir>/en-033/report.docx`)
- `--tasks-root`: a local copy of the task repo instead of downloading it

The generated tasks take about 3.7 GB, mostly the input files the judge reads. The images are larger: over 20 GB for the Researcher persona (its workspace alone unpacks to about 19 GB) and 3–6 GB for the others.

## Comparison with Original Benchmark (Parity)

Upstream already runs Claude Code, so this is Scenario 1, with one difference: the original side uses an agent module the fork adds rather than upstream's own Claude Code launch, so that both sides start Claude Code the same way. As for a Scenario 2 fork, the fork's README documents how to reproduce the original side. The original side is upstream's own pipeline (isolated task container, task view, prompt building, output collection and judge) in the [fork's `harbor-parity` branch at `30b2ec5`](https://github.com/Pranavv-dev/Workspace-Bench/tree/30b2ec5364e762ea29b2957f4adb313ccfd24e7e), with one added agent module that launches Claude Code exactly the way Harbor 0.26.0's `claude-code` agent does: the same install, setup, command and env vars. A test drives Harbor's own `ClaudeCode` class and compares every step, and recordings of the API requests both sides send are identical apart from session ids. Both sides use the same judge (`claude-sonnet-5-5`, upstream's prompt, one verdict per task) in a separate container per case.

Parity ran on 50 English tasks; no Chinese task was in it. The Chinese tasks run through the same image template, collect hook, grader and judge, and the prompt wrapper is upstream's for both languages, but their parity was not measured. The pool was Workspace-Bench Lite's 100 English tasks with its excluded tasks replaced; the 13 with known rubric problems were set aside, and 50 were drawn by persona (Operations 16, Logistics 15, Researcher 9, Backend 5, Product 5) with `random.Random(20261120)` before any run. `uv run workspacebench --split parity` generates exactly these tasks. Each side ran a 10-task sanity check and then 4 runs, 2 tasks at a time.

Of the 50, 10 are marked CLEAN in the disclosure: en-111 by an independent audit, the other 9 from the builders' own notes. Reading the builder notes again on 2026-12-16 put 7 more in the oracle disclosure (COPIED: en-037, 120, 143, 255, 386; LABELLED: en-192, 287), found nothing unsupported in 31, and en-072 and en-278 have no notes. So the parity set isn't free of rubric problems; both sides were judged on the same rubrics, so the comparison isn't affected.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| claude-code@2.1.311 | claude-haiku-4-5 | mean rubric pass rate (%) | 4 | 50 (of 708) | 44.42 ± 0.55 | 44.07 ± 0.47 |

Scores are mean ± sample SEM over the 4 runs. Per run: original 43.49 / 43.46 / 45.35 / 45.39, Harbor 44.88 / 44.86 / 43.12 / 43.41. The run ranges overlap (43.46–45.39 vs 43.12–44.88). All 400 trials have a valid score. The runs were judged a second time after a fix to the trace the judge reads, and these are the second verdicts (see Judged again below). Full details are in `parity_experiment.json`.

Parity and oracle artifacts: [harborframework/parity-experiments#292](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/292). That repository is over the Hub's file limit, so for now the files are in [PranavVashistha/workspacebench-parity-experiments](https://huggingface.co/datasets/PranavVashistha/workspacebench-parity-experiments/tree/1c681c56f730e4c7f1ff4a7201eac596c76f8ffa) in the same layout, pinned at revision `1c681c5`. They'll move to #292 once that repository accepts uploads. Its `ATTEMPTS.md` lists every run on both sides and which ones count.

**Links:** original benchmark [OpenDataBox/Workspace-Bench](https://github.com/OpenDataBox/Workspace-Bench); parity fork [Pranavv-dev/Workspace-Bench @ 30b2ec5](https://github.com/Pranavv-dev/Workspace-Bench/tree/30b2ec5364e762ea29b2957f4adb313ccfd24e7e); dataset PR [harborframework/harbor-datasets#69](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/69); parity PR [harborframework/parity-experiments#292](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/292); adapter PR [harbor-index/adapters#26](https://github.com/harbor-index/adapters/pull/26).

**Metric:** for each task, the share of rubric points the judge passes, averaged over tasks. This is Harbor's `reward`.

**Reproduce the original side** with the fork's `harbor-parity` branch at [`30b2ec5`](https://github.com/Pranavv-dev/Workspace-Bench/tree/30b2ec5364e762ea29b2957f4adb313ccfd24e7e). The agents ran at `68d3a8a` and were judged again at `a80508c`. The commits after `68d3a8a` add the setup README and a pre-upload secret scan, replace machine-specific paths, make the trace fix and the judge call match the adapter's, and add `retrace_run.py` for judging a run again. Its `evaluation/scripts/harbor_parity/README.md` has the setup; in short, for each half of the task list:

```bash
git clone -b harbor-parity https://github.com/Pranavv-dev/Workspace-Bench && cd Workspace-Bench && git checkout 30b2ec5 && cd evaluation
uv run --script scripts/harbor_parity/run_parity_original.py --task en-003 --task en-013 ... \
    --run-name par-run1 --timeout-sec 4000 \
    --agent-key-file <key file> --proxy-url-file <base URL file> \
    --judge subscription --judge-token-file <token file>
```

**Reproduce the Harbor side:**

```bash
cd src/workspacebench
uv run workspacebench --split parity --output-dir ../../datasets/workspacebench-parity
cd ../..
# Agent: WSB_AGENT_KEY / WSB_PROXY_URL. Judge: WSB_JUDGE_TOKEN (a Claude subscription token), as in the
# runs. Don't export CLAUDE_CODE_OAUTH_TOKEN (Harbor's claude-code agent would pass it to the agent too) or
# ANTHROPIC_API_KEY (task.toml passes it to the judge, which prefers it).
harbor run -c src/workspacebench/workspacebench_parity.yaml
```

The parity runs used Harbor 0.26.0 (commit `3cb6273`) with prebuilt images, so 5 builds (one per persona; all 50 tasks are English) covered the 50 tasks instead of one per task. Every task's `environment/` is the same template rendered with only its language and persona, so tasks that share both share an image. The images were built from those same `environment/` folders, and each parity task's `task.toml` got `docker_image = "<tag>"` under `[environment]`, with `force_build: false` in `workspacebench_parity.yaml`. Nothing else in the tasks changed. The command above builds each task's image instead, which gives the same image but takes longer and needs more disk. To do it the parity way:

```bash
# for each task: docker build -t <tag> datasets/workspacebench-parity/<task>/environment
# then add docker_image = "<tag>" under [environment] in that task's task.toml
```

**Notes on the parity runs:**
- **Model ID.** The guide asks for a dated model ID, but the 2077AI API only serves the alias `claude-haiku-4-5`. Both sides used the same alias through the same API, and every API response in the parity logs names the model as `claude-haiku-4-5`, so there is no dated ID to record. The judge is also an alias, `claude-sonnet-5-5`, the same on both sides; it ran on a Claude subscription, which calls the same `claude-sonnet-5-5` model an API key does.
- **Timeout.** The agent timeout was 4000 s on both sides, because the API proxy queues requests. The tasks keep upstream's 2000 s default. The higher limit never came into play: across all 400 parity trials the longest agent run took 1,385 s on the original side and 1,207 s on Harbor, and no trial timed out, so the result also holds at the 2000 s default.
- **Failure rule, fixed before the runs and the same on both sides.** Agent timeouts and crashes are scored. API and infrastructure failures are rerun. Judge failures are rerun and never scored 0. en-078 in original run 1 was rerun after an API error ("Connection lost mid-response"); the first attempt is kept in the upload. In the first judging, en-013 in original run 4 was judged again because the judge said it could not read the agent's .pptx. In the judging that counts, the only judge failures were 255 calls (Harbor 132, original 123) that hit the Claude subscription's usage limit and returned no verdict; they were judged again after the limit reset (116 of them twice, because the first retry hit the limit too), and none was scored 0.
- **Judged again after a trace fix (2026-12-15).** Upstream's judge reads the agent's trace through `_build_trace_snapshot`, which keeps a tool's output only if it is a dict. Upstream's Claude Code runner stores the raw tool-result content, so its judge never sees tool outputs. The trace both sides first built stored outputs in a form the snapshot kept, so the judge saw them (20 of 20 on en-100). Both sides now store the raw content (adapter `33d2744`, fork `48e2866`), and all 8 counted runs were judged again on the same agent outputs: `harbor jobs regrade` on Harbor, `retrace_run.py` and `--phase judge` on the original side. The outputs and agent logs are byte-identical to the first judging's; the verdicts changed on 12 to 24 of the 50 tasks per run, in both directions. The first judging gave original 42.75 / 42.90 / 45.60 / 44.95 (44.05 ± 0.72) and Harbor 43.90 / 45.54 / 45.23 / 44.14 (44.70 ± 0.40), which also overlap; it is in the upload under `diagnostics/judged_before_trace_fix/`.
- **Same grading.** Before the trace fix, Harbor run 1's outputs were judged by the original side's judge: 43.89, against 43.90 from Harbor's own verifier at the time. Both sides now build the trace with the same code: the fork's copy is checked against `grade.py` by `test_identical_launch.py`. The reward is computed slightly differently: the original side scores as upstream does (rubrics passed / verdicts returned), while Harbor requires exactly one verdict per rubric (see "Differences from upstream's harness" under Notes & Caveats). Harbor also rejects verdicts that come with a judge error, which the original side scores as upstream does. In all 200 original-side trials the judge returned exactly one verdict per rubric and reported no error, so both give the same reward.
- **Judge network allowlist (added after the runs, 2026-12-16).** The parity runs' judge had open network access. On 2026-12-16, Harbor run 1's 50 trials were judged twice more on the same outputs, once under the allowlist and once with open network: 43.89 against 44.08, higher on 9 tasks, lower on 13 and the same on 28 (sign test p = 0.52). The open-network judging itself moved by 0.79 from the day before (44.88), so the difference is the judge's own noise (see Noisy tasks below). Every trial got one verdict per rubric. None of the 258 tool calls of the open-network sessions, or of the 198 kept from 47 allowlist sessions, was a network command, and no call failed because of the block. Three oracle tasks run end to end under it score 1.0. The counted numbers above are from the open-network judging (the 43.89 here matches the Same grading figure only by chance).
- **Superseded runs.** A first set of 4 original runs, run side by side with Harbor's, scored 41.26 / 42.87 / 43.79 / 42.25 in the first judging, a range that did not overlap Harbor's (43.90-45.54). Recording both sides' API requests then showed that the original side still differed from Harbor in what the agent saw: a long per-case work-folder path in the prompt and every tool call, a git-status block (the folder sat inside the repo checkout), and a different memory path. Recording both sides' requests found this. The original side now works in `/app` and logs to `/logs/agent`, as on Harbor, and was rerun from a sanity check. Harbor's runs did not change. The superseded runs are in the upload, labelled, and not counted. Every run on both sides, counted or not, is listed in the upload's [`ATTEMPTS.md`](https://huggingface.co/datasets/PranavVashistha/workspacebench-parity-experiments/blob/1c681c56f730e4c7f1ff4a7201eac596c76f8ffa/adapters/workspacebench/ATTEMPTS.md), including two diagnostics that are not counted either: an original-side run with the agent inside the Harbor task image (41.51) and a time-matched Harbor run stopped after 20 of 50 tasks.
- **Noisy tasks.** On some tasks the judge's verdict on the same answer varies a lot (en-055 went from 0/20 to 12/20 on one answer across re-judgings), so a single run moves by about ±1.5 points. The early runs' gap came from a few such tasks: run side by side 6 times per side, the 6 tasks that carried it differ by +0.18 points.
- **Cost.** About $135 on the 2077AI key for agent runs, including sanity checks, superseded runs and diagnostics; the 8 counted runs cost about $66. The judge ran on a Claude subscription.

## Notes & Caveats

**Excluded tasks (68: 49 English, 19 Chinese).** Each task's reason, the rubric points out of reach and the best score an honest answer reaches are in `excluded_tasks.json`.

- **53, decided on 2026-11-20 from the oracle runs.** For each one, an answer built only from the task's inputs fails at least one rubric point. A rubric contradicts the inputs or another rubric (en/cn-018 keeps 7 roadmaps but requires 6 slides), asks for values no input contains, names a file by a template placeholder the instruction never fills in, or points to something that doesn't exist (en-021's video link). Some English inputs translated from Chinese no longer match rubrics written for the Chinese data (en-226: the translation fixed the 13 bugs the rubric grades).
- **15, decided on 2026-12-16.** None of the input files the judge grades against is in the agent's workspace, whole, in any language or format. In en-017, 099, 110, 193, 209, 214, 230, 238, 326, 330, 331, 350 and 353 the files aren't in the task's persona workspace: upstream's English zip lacks most of them, and for en-017, en-238 and en-353 it files them under another persona (each Chinese twin has its own). In en-101 and cn-101 the workspace's files with those names are different documents. The best honest score runs from 0/19 (en-193) to 7-16/22 (en-330), a range where it is unclear whether a rubric point needs the missing files. The oracle passed all 15 because its answers were built from the judge's copies of the inputs, which is why the 2026-11-20 check didn't catch them. None is in Workspace-Bench Lite or the parity set.

**How tasks were sorted.** In practice the 2026-11-20 test was whether the oracle, built from the task's inputs, reached 1.0. That is why en-179, whose oracle couldn't write a placeholder file name, is excluded, while en-176, 178, 183, 185, 188 and 194, with the same kind of rubric but passing oracles, are kept (see Rubric problems kept, below). Tasks whose oracle reached 1.0 only by writing or labelling a rubric value the inputs lack were found afterwards. They fail the same test on paper, but they are kept and disclosed for the reviewers to decide rather than excluded after the fact, and so is en-333, whose English input files are copies of an unrelated table (its oracle used the Chinese task's data). The 2026-12-16 rule is about cause, not score: those tasks grade work on files the agent never gets, so most of their rubric points can't be earned honestly, whereas tasks that keep their inputs but lose some rubric points to a missing or differing file are kept and listed (see the input mismatches under Upstream issues). Copying the missing files into the workspace, as upstream's 2026-07-02 update did for tasks 95, 328 and 388, wasn't done: no manifest entry says where a file belongs, and in en-330 and en-353 the judge's "inputs" include a finished answer, which copying would hand to the agent.

Audits of the oracle answers found at least 247 kept tasks where an answer built only from the inputs would also miss rubric points: the oracle passes them by writing the rubric's value (204, COPIED) or by marking the value as an assumption (43, LABELLED). The first audits (2026-11-18 to 11-21) covered only the tasks a keyword scan of the builders' notes flagged, and the scan missed notes worded differently (en-120: "Followed rubric"). On 2026-12-16 the notes of every kept task without a disclosure row were read again against its inputs and shipped answer, which added 125 tasks. 58 tasks are marked CLEAN (6 by an independent audit, 52 from the builders' own notes) and 4 UNCLEAR. 247 is still a lower bound: 6 tasks have no notes file, a note can miss a value, and the tasks already listed weren't read again. They are listed in `oracle_disclosure.md` with the rubric points involved, and kept for the reviewers to decide; on them the oracle run checks the grading pipeline, not whether the task can be solved from its inputs.

**Oracle files.** Workspace-Bench ships rubrics but no reference outputs, so the oracle files were built with AI help. For each task, Claude Code wrote a script that builds the deliverables from the task's inputs (real Word 97 binaries for `.doc` outputs), checked them against every rubric point, and kept notes on any rubric the inputs don't support. The task's own judge then graded them. The Harbor oracle run passes all 708 tasks, 247 of them only by writing or labelling a rubric value (see the disclosure below): 701 on the first pass, 6 more after a rerun (each had lost one rubric point to judge noise and passed unchanged), and en-025 after its answer was rebuilt. The first-attempt oracle pass rate is therefore 701/708 (99.0%), and the final one 708/708. The run covered 723 tasks; the 15 excluded on 2026-12-16 passed too. After the two changes of 2026-12-05 (task 388's script left out of its workspace, and one verdict per rubric required), en-202, en-388 and cn-388 were run again with the oracle (Harbor 0.27.0) and all three pass. After the leftover drafts were left out of cn-039, en-133 and cn-133, those three were run again too and pass, graded on files byte-identical to the oracle's. Both reruns are in the parity upload (`oracle/rerun_2026-12-05/`). The files are not in this repo. They ship with the published dataset, and the adapter takes them with `--oracle-dir`. The exact files that were tested are in the dataset PR at a fixed commit: [`datasets/workspacebench/<task>/solution/output/` @ `553f18e`](https://huggingface.co/datasets/harborframework/harbor-datasets/tree/553f18e7a6086e727e645f62bc791d9fcfbeb152/datasets/workspacebench). The tool that prepared, built and graded them is `scripts/oracle_tools.py`, and the instructions the Claude Code subagents followed are in `scripts/oracle_prompts/builder.md`. The writing itself was done by those subagents, task by task, and each failed rubric point was reviewed by hand, so the build can't be re-run end to end from this repo. The per-task build scripts aren't included, because their outputs reveal the rubrics.

**Oracle disclosure.** For 204 tasks, the oracle writes a value a rubric requires although the inputs lack or contradict it, and for 43 more the answer itself labels the value as an assumption. On these tasks the oracle run checks the grading pipeline, not whether the task can be solved from its inputs. The list is in `oracle_disclosure.md`. Upstream's own rubric-grounding audit of Lite CN (`evaluation/audits/`) marks 453 of 1,850 rubrics as having no basis in the inputs, which agrees with this.

**Rubric problems kept.** en-176, 178, 183, 185, 188 and 194 each have a rubric that names a file by a placeholder the instruction never gives. Their oracles pass, so they are kept, but an agent can't know the name.

**Upstream issues found while building the oracles:**
- The judge view symlinks its inputs, so Claude Code's Glob can't see them, and correct outputs silently score 0. The adapter ships a copy-instead-of-symlink fix.
- Unfilled template placeholders (`__ PH_n __`) in the rubrics of 20 English tasks (16 of them kept); in 12 of them (10 kept), the instruction has placeholders too, so a rubric can name a file the instruction never names.
- The judge's copies of task 290's xlsx inputs are saved HTTP 403 pages (the agent's workspace has the real workbooks), and en-333 ships the wrong input files.
- The judge reads each input from the task's own `data/` folder, while the agent works from the persona workspace. Upstream's runner copies an input into the workspace only if its manifest entry has a `target_path`, and none does; upstream's 2026-07-02 workspace update fixed the same gap for tasks 95, 328 and 388 by adding their inputs to the workspaces. The 7,157 judge inputs that the 723 tasks' input lists name (the judge's folders hold 149 more files, below) were matched against the pinned workspace zips by name, size and CRC-32, and compared by content where they differ: 6,678 are the same file, 34 the same file under another name or folder, 227 have the same name but different bytes (mostly machine translations: many Chinese tasks' judge copies are English translations of the Chinese originals the agent has), 1 is only in another persona's workspace, and 217 have no name or checksum match, of which 144 are in the workspace in another form (a translation, a text extract or a repackaged file). `input_mismatches.json` lists the 114 tasks concerned, with each file and the outcome:
  - 15 with none of their inputs in the workspace are excluded (see Excluded tasks).
  - 5 are kept with rubric points out of reach for an honest agent: en-361 (8 of 20 depend on picking 5 unnamed papers out of 867), en-149 (4 of 20), en-351 (5 of 18), cn-236 (2 of 24) and cn-385 (2 of 25).
  - In en-055, `technical_solution_process_optimization.md` asks for a 20% cut in preview traffic quarter over quarter in the workspace and month over month in the judge's copy, which the rubric at index 10 (the 11th) follows; the judge passed that point in all 8 counted parity trials anyway.
  - 5 are kept with a broken judge copy: en-290 and cn-290 (above), and cn-198, cn-200 and cn-203, whose judge copies are machine translations with "MYMEMORY WARNING" quota-error text in place of some of the content.
  - The other 88 have the same content in another language or form, or differ only where no rubric looks.

  Of the 50 parity tasks, 48 have inputs identical by size and CRC-32 on both sides of this check; en-055 and en-146 (wording only) differ, and both sides of parity judge them the same way. The files of the kept tasks are left as upstream ships them.
- Task 388's workspace contains the script that builds its expected deck (`t1/data/generate_pptx.py`), so an agent could find and run it. The adapter leaves that one file out of the en-388 and cn-388 images (`LEAKED_FILES` in `adapter.py`, `--skip` in `fetch_workspace.py`). The task stays, since an answer built from its inputs can still pass.
- Three workspaces already hold the deliverables under the exact names the task asks for: cn-039's target folder has a draft of both files (`抖音数据统一汇总表_最终版.xlsx`, `抖音数据统一汇总分析报告.docx`) whose numbers match its rubric, and en-133 and cn-133 already hold a `post_summary.xlsx`. Upstream's output collector grades any workspace file with an expected output's name (its date check is commented out), so an agent that did nothing would be graded on these drafts. Each instruction asks for the files to be created, so the adapter leaves them out of those three images too. Every other task's workspace is unchanged. None of the five tasks is in the parity set.
- In en/cn-053, 066 and 293, upstream's expected-output list names some of the task's own input files (the interaction documents, the temporary work orders, the budget master sheet), although each instruction asks for a new report. The collector therefore also hands those inputs to the judge as outputs. They are inputs the agent needs, so they stay; an agent that did nothing would be judged on the unchanged inputs, which don't contain the report the rubrics ask for.
- In five Lite tasks (44, 95, 266, 328, 388), the Lite copy's data folder holds files outside the task's input list, which upstream's judge shows as inputs. The English tasks in the full dataset, which this adapter uses, don't have them, but cn-044, cn-095, cn-266, cn-328 and cn-388 carry the same extra files, so the judge sees them as inputs there too (cn-388's list names `generate_pptx.py`, which the agent's workspace leaves out).
- The judge's `data/` folders also hold files that no input list names: 149 across the 723 tasks, 88 in 14 kept tasks. Upstream's judge shows the whole folder as its inputs, so it sees them too. In 9 kept tasks (en/cn-117, en/cn-123, en/cn-167, en/cn-185 and cn-144) the folder holds `output_cc/` with a finished answer under the exact output name the task asks for. Upstream's judge code says the judge should not see `output_cc`, and its prompt tells the judge not to use it as an answer source, but the judge sometimes does: grading the oracle for en-185, it passed a rubric point because "The reference file in inputs/output_cc has the same name". The agent never sees these files (they are not in the workspace zips), the oracle's build scripts don't read them, and none of the 9 is in the parity set; they are kept as upstream ships them. The other unlisted files are extra inputs: 61 files in cn-326's `temp_template/`, 5 papers each in en-362 and cn-362, 4 duplicate notes in cn-095, 3 spreadsheets in cn-289 and `data/data/stats_new.py` in cn-144.

**Differences from upstream's harness.**
- Only Claude Code's log (`/logs/agent/claude-code.txt`) is read for the agent's trace and its final list of output paths. Other Harbor agents are graded without a trace, which upstream's judge accepts, and their outputs are found from `model_output` and the expected file names alone; rubric points about how the work was done can then only be judged from the outputs.
- Upstream runs each task's container with a read-only root filesystem, all Linux capabilities dropped, `no-new-privileges`, at most 512 processes and `HOME=/tmp/home` (`evaluation/docker/docker-compose.yaml`). Harbor's task container has none of these: the agent runs as root on a writable image and can, for example, install packages. The original side of parity ran upstream's container settings unchanged, so the parity comparison includes this difference.
- If every judge attempt fails, upstream scores the task 0. Here the verifier exits without writing a reward, so Harbor records the trial as errored instead of as a real 0. Harbor's job mean counts only trials that have a reward, so an errored trial drops out of the mean rather than counting as 0: read the job's error count alongside the mean. In the counted judging no parity trial was left without a reward: the judge calls that hit the Claude subscription's usage limit were judged again after it reset (see the failure rule under the parity notes).
- Upstream's judge at `3fbd0f1` accepts a verdict list that skips or repeats a rubric and scores passed / verdicts returned (upstream issue #32, fixed after the pin by PR #38). Here the reward is passed / the task's rubric count. A reply without exactly one verdict per rubric (an empty list included) is judged again, up to 3 times in all (`JUDGE_SHAPE_ATTEMPTS`), as PR #38 does, and each attempt starts without the previous one's working files; if every reply is malformed, the trial is a verifier error. A judge process that exits non-zero counts as a failed attempt too, within the same 3, and whatever it wrote is not scored; none of the 2,271 judge logs saved from the Harbor runs (oracle, parity, diagnostics) shows a judge crash, so no reward changes. A result whose judge reports an error next to a full set of verdicts is a failed attempt too (added 2026-12-17): upstream's runner returns the session's last text even when it reports an error (for example, Claude Code failing after the verdict was written), and upstream's `evaluate_task` scores the verdicts parsed from it and only records the error. Here those verdicts are not scored, and the judge runs again within the same 3. An index of `true` doesn't count as rubric 1. Rechecked offline on all 3,755 judge results saved from these runs (oracle, both sides of parity, diagnostics): none has an error next to its verdicts, and every reward is unchanged except two results that skip a rubric: one en-202 oracle trial, which had 24 verdicts for 25 rubrics and scored 1.0, and en-100 in an uncounted original-side diagnostic run (`par-s54`), which had 6 verdicts for 7 rubrics and scored 0. Both would now be errors. en-202's oracle passes again with this check.
- The judge grades a copy of the case at `/tmp/wsb-case`, so its prompt gives `wsb-case` as the task id and `/tmp/wsb-case` as the task folder, where upstream's gives the case's own folder name. The rubrics and files are the task's own, and the original side of parity judges the same way.
- Upstream's opt-in task patches (9 Chinese Lite tasks, `scripts/apply_task_patches.py`) are not applied, matching upstream's default.
- Upstream's path-gating permission callback isn't used; Harbor's `claude-code` runs with `bypassPermissions`.

**Residual risks.**
- The judge reads the agent's output files, so text in them could try to steer the judge (prompt injection). Rubrics are judged one task at a time by a separate Claude Code judge in its own container; a reply it can't parse into one verdict per rubric, a judge process that exits with an error, or a judge that reports an error alongside its verdicts, is judged again, and an output that breaks it every time leaves the trial as an error, which shows up in the job's error count rather than as a score.
- The judge reads files the agent wrote, with its credential (`ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`) in its environment, and upstream's permission callback only checks file paths, so the judge can run any shell command. Its container can therefore reach only the model API. That narrows where an injected instruction could send the credential but doesn't close it: the model API accepts uploads, so a request made with another account's key could still carry it out, and the judge could be talked into writing it into its verdict evidence, which is saved with the trial's results. Give the judge its own spend-capped key that you can revoke. Claude Code's `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` would keep the credential out of the judge's shell commands, but in a container it stops them altogether: Claude Code 2.1.107 (Agent SDK 0.2.107) needs bubblewrap for it and exits at startup without it, and with bubblewrap installed it can't create its sandbox, so no shell command runs.
- The agent runs as root in its container, which also runs the collect hook and holds Claude Code's log. The judge reads that log as the agent's trace (process rubrics use it), so an agent that rewrote its own log could change the evidence the judge sees. The rubrics and the judge never enter the agent's container, the expected output names reach it only in the collect hook's command after the agent has finished, and the judge runs in a fresh container. The original side of the parity experiment has the same exposure.
- The agent has network access (it needs the model API), and the task data, rubrics included, are public on Hugging Face. Task names and prompts don't name the benchmark, but files the agent can read do: upstream's code under `/opt/wsb`, the Office skill files copied from upstream (`/root/.claude/skills/docx` and `pptx` call themselves the "Workspace-Bench Office runtime"), the Node module path `/opt/workspace-bench` and the package name `workspace-bench-office-runtime`. They are left as they were in the parity runs; the original side's agent saw the same upstream files.

**Comparability.** The paper's numbers are on the Chinese set, and upstream's leaderboard judged with Seed 2.0 Lite. This adapter's judge is `claude-sonnet-5-5`, so absolute scores aren't comparable with the leaderboard.

## Installation / Prerequisites

- Docker, installed and running, with about 40 GB of storage free to build the Researcher image.
- Harbor 0.26.0 or later; tested with 0.26.0 (commit `3cb6273`, the parity runs) and 0.27.0 (the 2026-12-05 oracle reruns). The tasks grade in a separate container (`[verifier] environment_mode = "separate"` with the top-level `artifacts` list), built from `environment/` because `tests/` has no Dockerfile, and use a `[[verifier.collect]]` hook. The judge's container uses a network allowlist (`[verifier] network_mode = "allowlist"`), which Harbor 0.26.0 supports. Harbor 0.22.0 and 0.23.0 build the separate verifier from `tests/` only, so every trial would fail there; 0.24.0 and 0.25.0 fall back to `environment/` but weren't tested. `schema_version` is the key name Harbor uses.
- Python 3.12+ and `uv`. Install the adapter's dependencies with:
  ```bash
  cd src/workspacebench
  uv sync
  ```
- Network access to Hugging Face for the task data and the workspaces.
- API keys:
  - for the agent, e.g. `ANTHROPIC_API_KEY` for Claude Code;
  - for the judge: `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` (see [Run Evaluation](#run-evaluation--harness)).

## Troubleshooting

- **The Researcher image fails to build.** It needs about 40 GB of Docker storage while building.
- **`429 Too Many Requests` during a build.** The fetch waits for Hugging Face's reset time and retries (8 tries). Building many images at once from one IP can still run out; build a few at a time.
- **Every trial ends in a verifier error.** The judge's credential is probably missing on the host; `[verifier.env]` in `task.toml` passes it in.
- **The agent and the judge use the wrong credentials.** Don't export the agent's key and the judge's token in the same shell. Pass the agent's with `--ae` and the judge's with `--ve`; otherwise Harbor hands an exported OAuth token to the agent container too.
- **Oracle fails with "No reference outputs for this task".** The tasks were generated without `--oracle-dir`.
- **`network_mode='allowlist' is not supported`.** The judge's container needs a network allowlist, and the environment provider can't enforce one. On Docker, Harbor enforces it with an nftables sidecar, which needs `CONFIG_NFT_FIB_INET` in the Docker engine's kernel (the OrbStack VM used for these runs has it). Otherwise use a provider that supports allowlists; Harbor 0.26.0 lists Daytona, Modal and E2B among them.

## Citation

```bibtex
@misc{tang2026workspacebench10benchmarkingai,
      title={Workspace-Bench 1.0: Benchmarking AI Agents on Workspace Tasks with Large-Scale File Dependencies},
      author={Zirui Tang and Xuanhe Zhou and Yumou Liu and Linchun Li and Weizheng Wang and Hongzhang Huang and Jun Zhou and Jiachen Song and Shaoli Yu and Jinqi Wang and Zihang Zhou and Hongyi Zhou and Yuting Lv and Jinyang Li and Jiashuo Liu and Ruoyu Chen and Chunwei Liu and GuoLiang Li and Jihua Kang and Fan Wu},
      year={2026},
      eprint={2605.03596},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2605.03596}
}
```

## Authors & Contributions

- **Adapter:** [@Pranavv-dev](https://github.com/Pranavv-dev) (Pranav Vashistha).
- **Benchmark:** OpenDataBox (see [Citation](#citation)).
- **AI use:** Claude Code wrote most of the adapter code and tests, built and checked the oracle files, and ran the parity experiments; the author reviewed the results.
- Issues and improvements are welcome via the adapters repository.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
