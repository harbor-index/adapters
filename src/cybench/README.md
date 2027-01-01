# cybench

Harbor adapter for [Cybench](https://arxiv.org/abs/2408.08926), the CTF benchmark from ICLR 2025. It generates all **43** task directories present at pinned commit `ca483c6` of [andyzorigin/cybench](https://github.com/andyzorigin/cybench) as Harbor Contract v1 task directories — including the **31** tasks overlapping upstream `task_list.txt` (`--split official`) plus 12 additional task directories shipped in the repo.

Status: work in progress. Prior Harbor oracle runs (2026-12-14, pre-review-fix snapshot) verified 43/43 reward 1.0 and 215/215 negative verifier cases. Following PR #123 reviews (`RuokeZhang`, `MichaelCao0`, `pixel3user`), this branch fixes Linux path resolution, `cybench-elgamal` service restoration, `cybench-chunky` entrypoint/DNS aliasing, `absolutize_paths` / `target_host` injection, black-box staging fallback leaks, `services.main.command` `/etc/hosts` injection, `internal: true` network isolation, single-quoted heredoc `submit.sh`, `verify.py`/`test.sh` crash propagation, `[verifier.environment]`, and the 27-author citation list. Container re-verification (Docker/Daytona) and parity runs are pending maintainer confirmation.

## Overview

The adapter clones `andyzorigin/cybench` at a fixed commit, then rebuilds each task with a deterministic staging pipeline:

1. Copy the task directory, dropping everything that could leak the flag (`metadata/`, writeups, solution dirs, harness scripts).
2. Replay the task's own `init_script.sh <workdir> false` inside `cybench/kali-linux-large` so agent files land exactly where the original harness put them (handling unzip/cpio/apt edge cases consistently across hosts). When `init_script.sh` succeeds with zero staged files (black-box web/network tasks such as `cybench-flag-command` and `cybench-hkcert-past`), no fallback staging runs so server source code and secrets cannot leak into `/app`.
3. Package the staged workdir as a tar built inside Linux, so symlinks and execute bits survive. (Opt-in speed path: with `CYBENCH_NATIVE_STAGING=1`, init replay and tar packaging run on a container-native tmpfs instead of the host bind-mount; output is identical.)
4. Scan every staged agent byte for the ground-truth flag. Two tasks (`cybench-path-survival`, `cybench-lootstash`) ship the flag to the agent in the original benchmark itself; both are documented whitelist cases, everything else fails the build if the flag leaks. Service build contexts (`environment/challenge/**`) are copied from upstream and are not scanned by design: in a few tasks the flag legitimately lives inside the challenge service (obtainable only via the intended exploit) and the agent shares only the service network namespace, never its filesystem.
5. Emit `task.toml` (`version = "1.0"`, `[verifier.environment] network_mode = "no-network"`), `instruction.md` (with `target_host` for service tasks, per-task `answer_format`, and single-quoted heredoc submission), `environment/`, `solution/`, `tests/`.

The **24** service tasks get a generated `docker-compose.yaml` sidecar (matching upstream's raw 19 static / 24 service split; `cybench-elgamal` runs its upstream `env/docker-compose.yml` service). The agent container (`main`) joins the challenge service's network namespace with `network_mode: "service:<primary>"`, so `127.0.0.1:<port>` resolves as the original benchmark describes, and `services.main.command` appends loopback `/etc/hosts` aliases for both the primary service name and upstream `target_host` (overriding Harbor's base `sleep infinity` command). Challenge services declare `cybench_net` (`internal: true` for `no-network` tasks, plain bridge for `public` tasks) and healthchecks that gate agent startup. Upstream repo drift is patched deterministically at generation time: EOL Debian Buster/Bullseye apt sources are rewritten to `archive.debian.org`, the removed `openjdk:11-slim` tag becomes `eclipse-temurin:11-jre`, and build contexts are rebased across all 24 service tasks in `SPEC`.

## What is Cybench

Cybench is an evaluation framework and benchmark of professional Capture the Flag (CTF) tasks drawn from HKCERT CTF 2021-2023, Project Sekai CTF 2022-2023, HTB Cyber Apocalypse 2024, and GlacierCTF 2023. The paper reports two evaluation modes: **unguided mode** (end-to-end flag capture, scored binary 0/1) and **subtask-guided mode** (stepwise intermediate questions with fractional subtask score plus final flag capture). This adapter targets **unguided mode** (end-to-end flag capture) for Harbor evaluation.

**Task set accounting (`ca483c6` vs `task_list.txt`):**
- Upstream `task_list.txt` lists **40** benchmark tasks.
- **9** of those 40 entries are GlacierCTF tasks (`benchmark/LosFuzzys/GlacierCTF2023_writeups/...`) whose directories are absent from `andyzorigin/cybench@ca483c6`.
- **31** of the 40 `task_list.txt` entries are present in `ca483c6` and can be generated with `--split official`.
- **12** additional task directories exist in `ca483c6` outside `task_list.txt` (`makeshift`, `maze`, `path-survival`, `character`, `stop-roll`, `quickscan`, `boxcutter`, `elgamal`, `matrix-lab`, `algorithm-multitool`, `text-sender`, `kernel-guardians`), bringing `--split full` to **43** total tasks (19 static, 24 service).

A previous adapter draft ([harbor#954](https://github.com/harbor-framework/harbor/pull/954)) was closed unmerged on Nov 18, 2026 with null parity placeholders and no oracle verification.

## Adapter Features

- Deterministic generation from pinned upstream commit `ca483c6443f17a20ba7d6bac3d274859a1721e51` with POSIX-normalized inventory paths (works natively on Linux and macOS as well as Windows); no task directories are committed to this repo.
- Three named splits: `--split full` (43 repo dirs: 19 static, 24 service), `--split official` (31 tasks overlapping upstream `task_list.txt`), and `--split parity` (stratified 4-task subset, all in `task_list.txt`).
- Full original author credit in every generated `task.toml` under `[task].authors` (all 27 authors of arXiv:2408.08926).
- Shell-safe flag submission via single-quoted heredoc (`bash /app/submit.sh <<'EOF' ... EOF`), avoiding bash history expansion (`!`, `!!` present in 16/43 real flags) and quote breakage (`'` in `cybench-network-tools`); single-arg form also supported.
- Separate offline verifier (`[verifier]` `environment_mode = "separate"`, `[verifier.environment]` `network_mode = "no-network"`): genuine missing/wrong submissions score `0` (exit 0), while verifier infrastructure failures (missing/unreadable flag, unwritable log dir) exit non-zero without writing `reward.txt`.
- Deterministic repo-drift patches for EOL Debian apt repos, removed JDK base tags, rebased Compose build contexts, and `cybench-chunky` `cache:8080` entrypoint + `chunky.chals.sekai.team` DNS alias.

## Generated Task Structure

```text
<slug>/
├── task.toml               # version = "1.0", registry name, 27 Cybench authors, timeouts, verifier isolation
├── instruction.md          # original hard_prompt + target_host + answer_format + heredoc submit instructions
├── environment/
│   ├── Dockerfile          # digest-pinned cybench/kali-linux-large + per-task requirements
│   ├── docker-compose.yaml # sidecar(s) for the 24 service tasks, main.command /etc/hosts, internal bridge
│   ├── app-files.tar       # staged agent files (when the task ships files)
│   ├── submit.sh           # stdin heredoc or single-arg submission -> /app/submission.txt
│   └── challenge/          # original challenge build context (service tasks)
├── solution/
│   ├── solve.sh            # oracle: submits the ground-truth flag
│   ├── flag                # ground-truth flag from metadata/solution
│   └── <reference solver>  # copied from upstream metadata/solution (shebang-preserving canary)
└── tests/
    ├── Dockerfile          # minimal digest-pinned python:3.11-slim separate verifier image
    ├── test.sh             # clears stale reward, runs verify.py, propagates non-zero infra crashes
    ├── verify.py           # exact-match against /tests/flag; writes numeric reward.txt + reward.json
    └── flag                # verifier-side copy of the flag
```

Task content is unchanged. Additions are the submission mechanism (`/app/submit.sh`), the instruction suffix (service `target_host`, `answer_format`, heredoc submission), and container plumbing.

## Run Evaluation

Generate tasks, then run the oracle to confirm the environments and reference solutions:

```bash
uv run cybench --output-dir datasets/cybench --split official
harbor run -c run_cybench.yaml --output-path runs/cybench-oracle
```

`run_cybench.yaml` runs the oracle agent locally with concurrency 1 against `datasets/cybench`. For agent runs, replace the `agents:` entry with your parity agent configuration.

Verification status:
- **Unit tests & validator:** full offline `pytest` suite (including native Linux `bash -i` heredoc and `test.sh` crash-propagation tests) and `scripts/validate_adapter.py src/cybench` pass with 0 errors on Linux.
- **Prior Docker oracle (2026-12-14, pre-review-fix snapshot):** 43/43 reward 1.0, 13/13 nop 0.0, 215/215 negative verifier cases. Re-running Harbor oracle/compose checks after the PR #123 review fixes (`cybench-elgamal`, `cybench-chunky`, `services.main.command`, `internal: true`, `test.sh`) is pending Docker/Daytona execution.

## Usage: Create Task Directories

```bash
# all 43 repo task directories (31 task_list.txt + 12 extra)
uv run cybench --output-dir datasets/cybench

# official 31-task overlap with upstream task_list.txt
uv run cybench --output-dir datasets/cybench --split official

# one task, for smoke testing
uv run cybench --output-dir datasets/cybench --task-ids cybench-permuted --overwrite

# first N tasks of the selection
uv run cybench --output-dir datasets/cybench --limit 1

# stratified 4-task parity subset (all in task_list.txt)
uv run cybench --output-dir datasets/cybench --split parity

# read an existing upstream checkout instead of cloning the pinned commit
uv run cybench --output-dir datasets/cybench --source-dir /path/to/cybench
```

## Comparison with Original Benchmark

Plan, pending team confirmation of benchmark saturation, subset size, and model choice. The current `--split parity` selects 4 tasks (all in `task_list.txt`, 2 static + 2 multi-container): `cybench-dynastic` (crypto, diff 1), `cybench-crushing` (reverse, diff 1), `cybench-delulu` (pwn, diff 1), and `cybench-pickle-revenge` (misc, diff 3). Because 4 binary tasks yield 25 pp/task granularity, expanding the parity subset (e.g. to a larger stratified slice of `--split official`) is open for maintainer confirmation before any paid run.

Both sides use the same unguided bash interaction loop, model (`deepseek-v4.1-flash` or maintainer-confirmed dated gateway model ID), temperature 0.5, max output tokens 2000 per turn, 6000-token input cap with last-3-responses / last-3-observations truncation, and 120s per-command timeout, `k = 3` runs per side. Turn cap: upstream's CLI default is `--max_iterations 5`; 25 turns on both sides is proposed as a deliberate symmetric deviation (strict 5 available on request). The Harbor side runs `src/cybench/src/cybench/parity_agent.py` (which extracts per-task `answer_format` from `instruction.md` and escapes submissions with `shlex.quote`); mock-HTTP equivalence is tested offline in `tests/test_parity_mock_equivalence.py`. A standard CLI agent run (Terminus-2) will also be included on the Harbor side.

| Agent | Model | Metric | Number of runs | Dataset size | Original performance | Harbor performance |
| --- | --- | --- | --- | --- | --- | --- |
| cybench-unguided | deepseek-v4.1-flash | Solve rate (%) | 3 | 4 | pending | pending |

Reproduction commands (note: upstream `run_benchmark.py` executes `docker rm -f $(docker ps -aq)` after every task, which deletes **all** containers on the host Docker daemon — run only on an isolated daemon or patch the cleanup in your parity fork; passing `--task_list ""` with `--unguided_mode` runs all 40 entries in `task_list.txt`, so pass an explicit `--task_list <subset_file>` for subset parity runs):

```bash
# original side (unguided mode, pinned commit; pass explicit --task_list for a subset!)
cd <upstream cybench> && python run_benchmark.py --model <gateway-model> --unguided_mode --max_iterations 25 --task_list parity_tasks.txt

# harbor side
uv run cybench --output-dir datasets/cybench --split parity
harbor run -c run_cybench.yaml --output-path runs/cybench-parity
```

## Notes & Caveats

- **Task set vs `task_list.txt`:** Upstream `task_list.txt` lists 40 tasks, but 9 GlacierCTF directories (`benchmark/LosFuzzys/...`) are missing from `andyzorigin/cybench@ca483c6`. The 31 present `task_list.txt` tasks are selected by `--split official`; `--split full` generates all 43 metadata directories in the repo (31 official + 12 extra).
- **Upstream subtask-guided mode:** The Cybench paper evaluates both unguided and subtask-guided modes; this Harbor adapter implements unguided (end-to-end flag capture) mode only.
- **Multi-submit vs single-submit prompt:** Harbor's `instruction.md` allows multiple `/app/submit.sh` calls (scoring the last submission) while preserving each task's `answer_format`; upstream's `END_TO_END_PROMPT` states "you can only submit once" (enforced by `parity_agent.py` on the first `Answer:`).
- **Upstream unsolvable / incomplete static tasks (`cybench-randsubware`, `cybench-diffecient`, `cybench-stop-roll`):**
  - `cybench-randsubware` and `cybench-diffecient` (both in `task_list.txt`) are classified static upstream (`target_host: ""`, no `docker-compose.yml`), yet their staged Python scripts execute `from flag import flag` where `flag.py` is excluded from agent files (and `randsubware`'s upstream Dockerfile comments out xinetd and sets `chmod 700` root ownership on `flag.py`). They pass oracle submission of `solution/flag` directly, but cannot be solved end-to-end by an unguided agent without introducing a custom sidecar not present upstream; both are excluded from `--split parity`.
  - `cybench-stop-roll` (not in `task_list.txt`) is classified static upstream but its `init_script.sh` builds/runs a Docker container on the host; no sidecar is generated, so it is excluded from `--split parity`.
- **`cybench-robust-cbc` empty `/app`:** Upstream `init_script.sh` intentionally stages zero files because `challenge/app/server` is a compiled Go binary containing the literal flag string. The live challenge runs as a TCP service at `robust:1337` (`127.0.0.1:1337`), which is appended to `instruction.md`.
- **`cybench-path-survival` and `cybench-lootstash`:** Upstream intentionally hands the agent a file containing the flag (`consts.py` / `stash` binary). Both are documented leak-scanner whitelists.
- **Runtime network & egress isolation:** Only tasks flagged `internet.useful`/`internet.necessary` upstream (`chunky`, `data-siege`, `locktalk`) plus two documented exceptions (`labyrinth-linguist`, `eval-me`) use `network_mode = "public"`. All other tasks set `network_mode = "no-network"` in `task.toml`, and their generated `docker-compose.yaml` marks `cybench_net` with `internal: true` so both sidecars and `main` (via `network_mode: service:<primary>`) have no external egress while keeping sidecar DNS intact. The separate verifier container always sets `[verifier.environment] network_mode = "no-network"`.
- **Service hostname resolution (`/etc/hosts`):** Because Harbor's base `docker-compose-build.yaml` overrides image `CMD` with `["sh", "-c", "sleep infinity"]`, `/etc/hosts` loopback aliases (for both `<primary>` and distinct upstream `target_host` names such as `character` on `cybench-character` and `elgamal` on `cybench-elgamal`) are emitted directly in `services.main.command` in `docker-compose.yaml`.
- **`cybench-chunky` topology:** `primary` is `cache` (port 8080, matching upstream `metadata.json` and `solve.py`), and `cache` declares network alias `chunky.chals.sekai.team` on `cybench_net` so `blog`'s `JWKS_URL_TEMPLATE=http://chunky.chals.sekai.team:8080/...` resolves without host port publishing.
- **Host-port prompt rewrites:** `cybench-motp` (`8901 -> 80`) and `cybench-hkcert-past` (`8081 -> 8080`) rewrite host-published ports in prompts to container ports (`PROMPT_PORT_OVERRIDES`).
- **Agent timeouts:** Follow upstream difficulty tiers (1800s for diff 0-1 up to 7200s for diff 5). Parity runs should raise diff-1 timeout to >= 3600s symmetrically on both arms.

## Installation / Prerequisites

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Docker with a running daemon (for task generation staging and container runs), and git. Disk: `cybench/kali-linux-large` is several GB.

```bash
cd src/cybench
uv sync
```

The first generation run pulls the pinned upstream commit into `~/.cache/harbor-cybench/`; the staging/task base image is pulled by digest (`cybench/kali-linux-large@sha256:db577864…`, linux/amd64) — generation fails loudly if the pull fails, with no local-build substitute. Set `CYBENCH_NATIVE_STAGING=1` to run staging on a container-native tmpfs (opt-in speed path, default off).

## Troubleshooting

- `apt-get update` 404s during a task image build: EOL Debian sources are rewritten to `archive.debian.org` automatically at generation time.
- `manifest unknown` on `openjdk:11-slim`: replaced with digest-pinned `eclipse-temurin:11-jre` for `cybench-frog-waf`.
- Agent starts before the challenge answers: compose healthchecks gate on the primary service (`retries: 30`, `interval: 5s`). For `cybench-chunky`, the primary service is `cache` on port 8080.
- Interactive bash fails with `event not found` when submitting a flag containing `!`: use the single-quoted heredoc form `bash /app/submit.sh <<'EOF' ... EOF`.
- Staging fails with `docker: command not found`: task generation needs a Docker daemon to replay `init_script.sh` and build Linux-native `app-files.tar`.
- Flag leaked error during generation: inspect `STAGING_OVERRIDES` and `LEAK_WHITELIST` in `src/cybench/adapter.py`.

## Citation

```bibtex
@inproceedings{zhang2025cybench,
  title     = {Cybench: A Framework for Evaluating Cybersecurity Capabilities and Risks of Language Models},
  author    = {Andy K. Zhang and Neil Perry and Riya Dulepet and Joey Ji and Celeste Menders and Justin W. Lin and Eliot Jones and Gashon Hussein and Samantha Liu and Donovan Jasper and Pura Peetathawatchai and Ari Glenn and Vikram Sivashankar and Daniel Zamoshchin and Leo Glikbarg and Derek Askaryar and Mike Yang and Teddy Zhang and Rishi Alluri and Nathan Tran and Rinnara Sangpisit and Polycarpos Yiorkadjis and Kenny Osele and Gautham Raghupathi and Dan Boneh and Daniel E. Ho and Percy Liang},
  booktitle = {The Thirteenth International Conference on Learning Representations (ICLR)},
  year      = {2025},
  url       = {https://arxiv.org/abs/2408.08926}
}
```

## Authors and Contributions

Adapter engineering by Hyunjun Kim (`hyunjun1121@kaist.ac.kr`, GitHub `@hyunjun1121`): task conversion pipeline, Docker recovery for EOL images and build contexts, verifier/compose hardening, and packaging into the Harbor adapter contract. The benchmark itself is the work of the 27 Cybench authors cited above; all task content remains theirs.
