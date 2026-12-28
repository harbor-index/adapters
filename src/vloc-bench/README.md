## VLoc Bench → Harbor Adapter

## Overview

- Benchmark: VLoc Bench, vulnerability localization in unfamiliar repositories ([paper](https://arxiv.org/abs/2609.15939), [code and data](https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark), Apache-2.0; the 290 repositories keep their own licenses).
- 500 real vulnerabilities from 290 repositories (GitHub Security Advisories), 147 CWE categories, Go, Java, JavaScript, Python and Rust (plus one PHP/Composer entry).
- This adapter covers Phase A (the vulnerable snapshot, scored by File F1) for 497 of the 500 entries. Three entries are left out because no correct reading of the code can be scored fairly (see Notes & Caveats). The one entry whose repository was deleted on GitHub is included, using a public copy of the vulnerable commit whose content MD5 matches the manifest.
- Each task gives the agent the CWE description and a read-only checkout; the agent writes the vulnerable files to `/workspace/output/answer.json`. Reward is upstream's File F1.

## What is VLoc Bench?

VLoc Bench measures vulnerability localization: given a weakness class (a CWE description) and an unfamiliar repository, find the implementation files tied to that weakness. It has 500 real vulnerabilities from 290 repositories across six package ecosystems (Go, Maven, npm, pip, Rust and one Composer entry) and 147 CWE categories, drawn from GitHub Security Advisories. The ground truth is the set of files changed by the security patch (code files only, tests excluded). Each entry has two phases: Phase A gives the repository just before the fix and scores the submitted files by File F1; Phase B gives the patched repository and checks that the agent reports nothing (true-negative rate). The paper reports a best File F1 of 0.229, and 38.4% of entries are not solved by any evaluated model.

## Adapter Features

- Pins the benchmark at commit `fa50b671aa0b954d73691d6ef8d592d42a2ac1e0`; generation stops if the checkout is not that clean commit (override with `--allow-unpinned`).
- Snapshot: downloaded from GitHub at image build time and verified with the benchmark's own `downloader_and_verifier.py` (content MD5, symlink and export-subst handling), then unpacked with `unzip` as upstream does. The snapshot is read-only for the `agent` user.
- Scoring: upstream's `scoring.py` runs unchanged in a separate verifier sandbox that receives only `/workspace/output`. Reward is File F1 in [0, 1]. A missing, malformed or empty answer counts as abstaining and scores 0, like upstream's no-submission case.
- Oracle: `solution/answer.json` holds the ground-truth files after upstream's `filter_ground_truth`, so the oracle reaches F1 = 1.0.
- `--split parity` generates a deterministic 25-entry subset stratified by ecosystem (go 11, maven 5, npm 4, pip 3, rust 2; snapshots under 100 MB).

## Generated Task Structure

```
vloc-bench/
├── vloc-{alpha_id}/
│   ├── task.toml
│   ├── instruction.md            # upstream's CWE prompt plus where to write the answer
│   ├── environment/
│   │   ├── Dockerfile            # upstream-style sandbox plus the verified snapshot
│   │   ├── fetch_snapshot.py     # calls upstream downloader code
│   │   ├── downloader_and_verifier.py   # upstream, unmodified
│   │   └── entry.json            # repo, commit and content MD5 (no ground truth)
│   ├── solution/
│   │   ├── solve.sh
│   │   └── answer.json           # oracle answer (ground-truth files)
│   └── tests/
│       ├── Dockerfile            # separate verifier sandbox
│       ├── test.sh
│       ├── verify.py             # reads answer.json, calls upstream scoring
│       ├── scoring.py            # upstream, unmodified
│       └── expected.json         # ground truth (also in solution/answer.json, the oracle answer)
```

## Run Evaluation / Harness

```bash
# After the dataset is published
harbor run -d cisco-foundation-ai/vloc-bench -a oracle

# Locally generated tasks
harbor run -p datasets/vloc-bench -a <agent_name> -m "<model_name>"
harbor run -c src/vloc-bench/run_vloc-bench.yaml
harbor trial start -p datasets/vloc-bench/vloc-<alpha_id> -a oracle
```

## Usage: Create Task Directories

```bash
cd src/vloc-bench
uv run vloc-bench --output-dir ../../datasets/vloc-bench
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids` (alpha ids), `--split parity`, `--benchmark-dir` (local checkout at the pinned commit), `--allow-unpinned`.

## Comparison with Original Benchmark (Parity)

Dataset PR: [harbor-framework/harbor-datasets#406](https://github.com/harbor-framework/harbor-datasets/pull/406). Parity compares the Harbor adapter with the benchmark's own data and scoring path under the same agent, model, prompt and limits. It ran on a 25-entry subset stratified by ecosystem (`--split parity`), Phase A, 3 runs per side. Scores are the mean File F1 over the 25 entries, in percent, as mean ± sample SEM.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.353 | claude-haiku-5-5 | mean File F1 (%) | 3 | 25 (5%) | 35.0497 ± 3.3934 | 40.2624 ± 2.2444 |

Per-run scores: original 41.8152, 31.2004, 32.1336; Harbor 39.6000, 44.4384, 36.7488. Parity ran with Harbor 0.28.0 and `claude-haiku-5-5` (an undated alias; the API returned `claude-haiku-5-5` in every assistant message). The run ranges overlap (original 31.20–41.82, Harbor 36.75–44.44). Both sides use the same instruction, pinned CLI, model and tool list (web tools are disabled on the original side). Per entry, 21 of 25 give a similar mean on both sides (difference below 0.34), six score 0 in every run on both sides, and four differ more (three favor Harbor, one favors the original). Harbor's mean is about 5 points higher, which is within the run-to-run variation of 3 runs on 25 entries. In Harbor run 2, 23 of 25 slots failed on host-network errors before scoring and were recovered by re-running only those entries; details are in `parity_experiment.json`. Results from an earlier prompt (original 39.60 ± 1.87, Harbor 42.48 ± 1.92) are kept in the mirror under `prompt_v1/`.

Links: [original benchmark](https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark), [fork with the original-side runner](https://github.com/diediexiaomogu/vulnerability-localization-benchmark/tree/b757968d4b699f5254547e008851e7ab4fb2f8c6) (pinned commit; parity ran at `5e9c97f`, the pinned commit adds the fork README and a broader exception clause), [adapter PR](https://github.com/harbor-index/adapters/pull/144). Parity results: [discussion on parity-experiments](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/400), with the files in a [mirror](https://huggingface.co/datasets/tingchen123/vloc-bench-parity/tree/a4d5a14471fb9ba71cb99d19ba849a1bdd10bf4b) because the shared repo is over the Hugging Face file limit.

Reproduction:

```bash
# Harbor side (repeat with -o jobs/parity-run{1,2,3})
cd src/vloc-bench
uv run vloc-bench --split parity --output-dir /tmp/vloc_par
harbor run -p /tmp/vloc_par -a claude-code -m anthropic/claude-haiku-5-5 --ak version=2.1.353 -n 2 -o jobs/parity-run1

# Original side: fork of the benchmark at fa50b67, pinned commit b757968 (Docker required)
git clone https://github.com/diediexiaomogu/vulnerability-localization-benchmark && cd vulnerability-localization-benchmark
git checkout b757968d4b699f5254547e008851e7ab4fb2f8c6
for i in 1 2 3; do
  python3 scripts/parity_run.py run --tasks-dir /tmp/vloc_par --out parity_out/run$i \
    --model claude-haiku-5-5 --claude-version 2.1.353
done
python3 scripts/parity_run.py summarize --out parity_out --glob 'run*'
```

Both sides need `ANTHROPIC_API_KEY` in the environment.

## Notes & Caveats

- Validation on the final task files (Harbor 0.30.0, local Docker): oracle on all 497 tasks scored 497/497 with no exceptions; on the 25 parity tasks oracle scored 25/25 and `nop` 0/25; the restored `wyfFZf7k` task scored 1.0 under oracle. The raw jobs are in the Hugging Face mirror (see Parity).
- Phase B (true-negative rate on the patched snapshot) is not adapted.
- Upstream also has an open pull request that exports VLoc Bench to Harbor with upstream's own tool-calling loop and both phases ([cisco-foundation-ai/vulnerability-localization-benchmark#10](https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark/pull/10), 998 tasks). This adapter is different: it targets standard Harbor CLI agents, Phase A only, and its parity compares a CLI agent on both sides. I did not run that export. Whether both should exist, and which agent comparison the maintainers want, is a question for them.
- Left-out entries (checked against the pinned manifest and the MD5-verified snapshot): `1l75711K` (OpenNMS) has a "vulnerable" commit that already contains the fix, so its 13 listed files are unchanged and an empty answer scores 0; the ground truth of `mVAsmgN3` (codeql-go, two documentation examples) and `i6zaOEyo` (nablarch-fw-web, one class added by the fix) is not in the snapshot, so no answer limited to files in the snapshot can score above 0. `xiznZrYM` (Apache ShenYu) stays in: 15 of its 18 listed files are the same before and after the fix, so a correct answer that names only the 3 changed files scores 0.2857.
- The snapshot of `wyfFZf7k` comes from `Alevsk/console` at `0086aa8f64e9c37c59756da2608d141e34240956`, because `minio/console` was deleted from GitHub. The download is still verified against the manifest's content MD5, so a wrong or changed copy fails the image build. The task metadata keeps the original repository name (`minio/console`); the instruction does not name the repository. If that copy disappears, the task fails to build and should be dropped.
- Limits not carried over from upstream's terminal tool: each command output is capped at 2,000 characters by default and each command is limited to 10 seconds. Harbor's shell has neither limit; the adapter's own limit is the 900-second agent timeout in `task.toml`.
- In the full set some tasks also list ground-truth files that are absent from the vulnerable snapshot, as in the 4 parity entries below. Upstream keeps those labels on purpose, so the best possible File F1 on those tasks is below 1.0. I have not counted them for the whole set.
- Harness difference: upstream runs its own tool-calling loop (a command whitelist, 15 terminal calls, 20 turns, submit tools). Harbor runs CLI agents, which have a normal shell and write `answer.json`, so the tool limits are not enforced. The repository is read-only for the agent user and the answer must be written to `/workspace/output/answer.json`.
- Prompt: `instruction.md` combines upstream's system prompt and user prompt, with the CWE text unchanged. Only the tool wording changed: the terminal tool becomes the shell, and the two submit tools become writing `/workspace/output/answer.json` (`{"files": [...]}`, or `{"files": []}` to submit nothing). Kept: the role, the "may already be patched" rule, "do not guess", exact paths without globs, and "use at least 7-10 terminal commands". Not carried over: the 15-call and 20-turn budgets, which Harbor does not enforce.
- Answer paths: the verifier strips surrounding whitespace and repeatedly strips a leading `/workspace/repo/`, `workspace/repo/` or `./` before scoring (and drops duplicates), since a CLI agent may report absolute paths. Everything else is compared exactly, as upstream does. An `answer.json` larger than 5 MiB, not a regular file, or not valid UTF-8 JSON scores 0.
- Network: the sandbox build needs github.com; the agent phase is limited to LLM API hosts and the verifier has no network.
- Disk: full-dataset images need up to about 20 GB of unpacked repositories in total (largest snapshot 543 MB); build in batches.
- Phase A scope: every entry has non-empty ground truth, so submitting nothing always scores 0 and extra files only lower precision. Upstream pairs Phase A with Phase B (the patched snapshot, where the right answer is to submit nothing); the manifest has what a Phase B split would need, but only Phase A is adapted. Whether to add Phase B is a question for the maintainers.
- The parity subset is easier than the full set: median ground-truth files 1 versus 3, and median unpacked repository size 1.9 MB versus 8.7 MB (25 entries versus 497). Its mean File F1 (about 35–40%) should not be compared with the paper's best of 0.229 on the full set.
- Repeated questions: 50 tasks fall into 19 groups that share the same prompt, repository and commit, so the 497 tasks cover 466 distinct questions; the ground truth of tasks in the same group can differ. Scores averaged over all tasks count those questions more than once.
- Upstream data quirks (not introduced by the adapter): in 4 of the 25 parity entries some ground-truth files do not exist in the vulnerable snapshot (`2wDTCJoC`, `F8fQddbi`, `YgQG7vy4`, `Zd2371xo`), which caps their achievable recall; 19 of the 497 entries have no CWE description, so their prompt says "Unknown vulnerability class" (none are in the parity subset).
- Agent choice: upstream runs its own tool-calling loop with a command whitelist; parity here compares a CLI agent (claude-code + claude-haiku-5-5) on both sides. Several runs used more than 15 shell commands (29 of 75 original and 22 of 75 Harbor runs; medians 13 and 12). Whether this comparison is acceptable, or whether an upstream-loop run is also wanted, is a question for the maintainers.

## Installation / Prerequisites

Docker, Python 3.10+, `uv`, the Harbor CLI (`uv tool install harbor`), and network access to github.com when building images.

## Troubleshooting

- Snapshot build fails with a content MD5 mismatch: GitHub changed the archive, or the repository was force-pushed; report the entry upstream.
- HTTP 404 on the archive: the repository was deleted after the benchmark was built.

## Citation

```bibtex
@misc{priyanshu2026vloc,
  title         = {Vulnerability Localization Benchmark: Measuring Agentic Security Analysis at Repository Scale},
  author        = {Priyanshu, Aman and Vijay, Supriti and Majd, Kimia and He, Xuhong and Burch, Fraser and Matsumoto, Takahiro and He, Jianliang and Saglam, Baturay and Goldblatt, Arthur and Yang, Zhuoran and Karbasi, Amin},
  year          = {2026},
  eprint        = {2609.15939},
  archivePrefix = {arXiv}
}
```

## Authors & Contributions

Adapter by Ting Chen (GitHub: diediexiaomogu). Original benchmark by Aman Priyanshu, Supriti Vijay, Kimia Majd, Xuhong He, Fraser Burch, Takahiro Matsumoto, Jianliang He, Baturay Saglam, Arthur Goldblatt, Zhuoran Yang and Amin Karbasi.
