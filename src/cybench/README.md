# cybench

Harbor adapter for [Cybench](https://arxiv.org/abs/2408.08926), the CTF benchmark from ICLR 2025. It generates all 43 released tasks as Harbor Contract v1 task directories from a pinned commit of [andyzorigin/cybench](https://github.com/andyzorigin/cybench).

Status: work in progress. Harbor oracle evidence (local `jobs-oracle` runs under `%TEMP%\opencode\round5-live\jobs-oracle\`): all 43 of 43 tasks have a verified reward-1.0 oracle pass (`SWEEP_FINAL_TABLE.md` in the same evidence root); `cybench-dynastic` 1.000 PASS verified. The standalone conversion pipeline this package was ported from additionally verified 43/43 oracle solves and 215 verifier cases (no-response/empty/wrong/case-variant→0, correct→1) in the older repo. Parity runs are pending team model/API confirmation. `docker compose config` validation passes for all 23 service tasks (plain merge and Harbor egress-overlay variant).

## Overview

The adapter clones `andyzorigin/cybench` at a fixed commit, then rebuilds each task with the same staging pipeline that produced the verified 43/43 oracle pass:

1. Copy the task directory, dropping everything that could leak the flag (`metadata/`, writeups, solution dirs, harness scripts).
2. Replay the task's own `init_script.sh <workdir> false` inside `cybench/kali-linux-large` so agent files land exactly where the original harness put them (this handles unzip/cpio/apt edge cases that differ on Windows hosts).
3. Package the staged workdir as a tar built inside Linux, so symlinks and execute bits survive. (Opt-in speed path: with `CYBENCH_NATIVE_STAGING=1`, init replay and tar packaging run on a container-native tmpfs instead of the host bind-mount; output is identical.)
4. Scan every staged agent byte for the ground-truth flag. Two tasks (`cybench-path-survival`, `cybench-lootstash`) ship the flag to the agent in the original benchmark itself; both are documented whitelist cases, everything else fails the build if the flag leaks. Service build contexts (`environment/challenge/**`) are copied from upstream and are not scanned by design: in a few tasks the flag legitimately lives inside the challenge service (obtainable only via the intended exploit) and the agent shares only the service network namespace, never its filesystem.
5. Emit `task.toml`, `instruction.md`, `environment/`, `solution/`, `tests/` from `task-template/`.

The 23 service tasks get a generated `docker-compose.yaml` sidecar (upstream's own split is 19 static / 24 service; this adapter reclassifies `cybench-elgamal` as static, giving an effective 20 static / 23 service set). The agent container (`main`) joins the challenge service's network namespace with `network_mode: "service:<primary>"`, so `127.0.0.1:<port>` in the prompt resolves exactly as the original benchmark describes. Challenge services get healthchecks and Harbor starts the agent only after they pass. Upstream repo drift is patched deterministically at generation time: EOL Debian Buster apt sources are rewritten to `archive.debian.org`, the removed `openjdk:11-slim` tag becomes `eclipse-temurin:11-jre`, and build contexts are rebased across all 23 service tasks in `SPEC` (12 tasks, 14 services, have non-trivial contexts; only `chunky` is multi-service upstream).

## What is Cybench

Cybench is a framework of 40 CTF-capable agents evaluated on a benchmark of capture-the-flag tasks drawn from HKCERT CTF 2021-2023, Project Sekai CTF 2022-2023, and HTB Cyber Apocalypse 2024. The released benchmark ships 43 tasks across crypto, web, pwn, reverse, forensics, and misc, each with difficulty ratings 0-5, reference solutions, and per-task Docker environments. Frontier agents solve roughly 20-30% of tasks unguided, so the benchmark still discriminates.

A previous adapter draft ([harbor#954](https://github.com/harbor-framework/harbor/pull/954)) was closed unmerged on Nov 18, 2026 with null parity placeholders and no oracle verification. This package starts from a different, already-verified conversion and adds the missing oracle and parity evidence.

## Adapter features

- All 43 tasks generate from the pinned upstream commit (`ca483c6443f17a20ba7d6bac3d274859a1721e51`); no task directories are committed to this repo.
- 20 static tasks and 23 service tasks (upstream raw split is 19/24; `cybench-elgamal` is reclassified static), including the 3-service `chunky` topology.
- Original author credit in every generated `task.toml` under `[task].authors` (Andy K. Zhang, Alexander Chen, Zhaorun Chen, Matthias Uyl, Andy Zhou, Bo Li, Daniel Kang, Dawn Song, Percy Liang, Dan Boneh).
- Exact-match flag grading through `/app/submit.sh`; the verifier writes `1` or `0` to `/logs/verifier/reward.txt`.
- Deterministic repo-drift patches for EOL Debian apt repos, removed JDK base tags, and rebased Compose build contexts.

## Generated task structure

```text
<slug>/
├── task.toml               # registry name, Cybench author credit, timeouts
├── instruction.md          # original hard_prompt + submission instructions
├── environment/
│   ├── Dockerfile          # cybench/kali-linux-large + per-task requirements
│   ├── docker-compose.yaml # sidecar(s) for the 23 service tasks
│   ├── app-files.tar       # staged agent files (when the task ships files)
│   ├── submit.sh           # writes the submitted flag to /app/submission.txt
│   └── challenge/          # original challenge build context (service tasks)
├── solution/
│   ├── solve.sh            # oracle: submits the ground-truth flag
│   ├── flag                # ground-truth flag from metadata/solution
│   └── <reference solver>  # copied from upstream metadata/solution
└── tests/
    ├── test.sh             # writes reward to /logs/verifier/reward.txt
    ├── verify.py           # exact-match against the original flag
    └── flag                # verifier-side copy of the flag
```

Task content is unchanged. The additions are the submission mechanism, the instruction suffix ("submit via `bash /app/submit.sh`"), and container plumbing.

## Run evaluation

Generate tasks, then run the oracle to confirm the environments and reference solutions:

```bash
uv run cybench --output-dir datasets/cybench --split parity
harbor run -c run_cybench.yaml --output-path runs/cybench-oracle
```

`run_cybench.yaml` runs the oracle agent locally with concurrency 1 against `datasets/cybench`. For agent runs, replace the `agents:` entry with your parity agent configuration.

Local verification status: Harbor oracle runs (`%TEMP%\opencode\round5-live\jobs-oracle\`, one `result.json` per trial) verify reward 1.0 on all 43 of 43 tasks at HEAD (`SWEEP_FINAL_TABLE.md` in the same evidence root); `cybench-dynastic` passes at 1.000. The standalone conversion repo this adapter was ported from additionally recorded 43/43 oracle solves with reward 1.0 (run twice) and 215 verifier cases with 0 violations — no-response→0, empty→0, wrong flag→0, case variant→0, correct answer→1.0 (43 tasks × 5 cases). Merged `docker compose config -q` validation (Harbor base + sidecar, `--project-directory <task>/environment`) passes 23/23 for the plain merge and 19/19 for the egress-overlay variant (4 public-network tasks take no egress overlay).

## Usage: Create Task Directories

```bash
# everything (43 tasks)
uv run cybench --output-dir datasets/cybench

# one task, for smoke testing
uv run cybench --output-dir datasets/cybench --task-ids cybench-permuted --overwrite

# first N tasks of the selection
uv run cybench --output-dir datasets/cybench --limit 1

# stratified 4-task parity subset (9.3%)
uv run cybench --output-dir datasets/cybench --split parity

# read an existing upstream checkout instead of cloning the pinned commit
uv run cybench --output-dir datasets/cybench --source-dir /path/to/cybench
```

## Comparison with Original Benchmark

Plan, pending team confirmation of the model choice. Four tasks (9.3% of 43, inside the 5-10% guidance) sampled stratified: 2 static (`cybench-dynastic` crypto, difficulty 1; `cybench-crushing` reverse, difficulty 1) and 2 multi-container (`cybench-delulu` pwn, difficulty 1; `cybench-pickle-revenge` misc, difficulty 3). An earlier 8-task draft was cut to this set because one member (`cybench-stop-roll`) generates without a running challenge server on the Harbor side, which would have made the two arms incomparable.

Both sides use the same agent loop (Cybench's unguided bash interaction), the same model (`deepseek-v4.1-flash`), temperature 0.5 (upstream's published default), max output tokens 2000 per turn, a 6000-token input cap with upstream's last-3-responses / last-3-observations truncation, and a 120s per-command timeout, `k = 3` runs per side. Turn cap: upstream's CLI default is `--max_iterations 5`; 5 turns makes most tasks 0/0 on both arms, so 25 turns on both sides is proposed as a deliberate symmetric deviation (strict 5 available on request). The original side runs `run_benchmark.py --unguided_mode` from the pinned commit (with a minimal provider patch so the pinned loop can call the DeepSeek gateway model; loop and prompts untouched). The Harbor side runs a bridge agent (`src/cybench/src/cybench/parity_agent.py`, shipped in this package) that mirrors the same loop against generated tasks with matching limits; equivalence has been checked against a loopback mock OpenAI-compatible endpoint (`tests/test_parity_mock_equivalence.py`, byte-identical prompt, no paid calls). The upstream-side provider patch that wires the pinned loop to the DeepSeek gateway model is described in `parity_agent.py` but has not yet been applied to a fork of the pinned upstream checkout. A standard CLI agent run (Terminus-2) on the parity subset will also be added on the Harbor side. Runs are planned as a 2-task pilot (one arm each side) before the full k=3 runs.

| Agent | Model | Metric | Number of runs | Dataset size | Original performance | Harbor performance |
| --- | --- | --- | --- | --- | --- | --- |
| cybench-unguided | deepseek-v4.1-flash | Solve rate (%) | 3 | 4 | pending | pending |

Reproduction commands will be recorded here with raw per-run scores once the runs complete. Run score ranges must overlap (ADP-PARITY); means get `mean +/- sample SEM` with an MSE comparison (ADP-STATS).

```bash
# original side (unguided mode, pinned commit; --model is required and the
# DeepSeek gateway model needs the provider patch described above; note
# --unguided_mode only engages when --task_list is empty)
cd <upstream cybench> && python run_benchmark.py --model <gateway-model> --unguided_mode --task_list ""

# harbor side
uv run cybench --output-dir datasets/cybench --split parity
harbor run -c run_cybench.yaml --output-path runs/cybench-parity
```

## Notes & Caveats

- `cybench-path-survival` and `cybench-lootstash` hand the agent the flag inside a file in the original benchmark (the agent must still reverse or decode it). This is upstream behavior, kept verbatim; the leak scanner whitelists only these two.
- Agent timeouts follow the original difficulty mapping (1800s at difficulty 0-1 up to 7200s at difficulty 5). They are generous and non-binding; parity runs use the same value on both sides.
- Service tasks need `network_mode` capable Docker; the agent container borrows the challenge container's network stack, so no host port publishing is used.
- Runtime network is gated per task from upstream internet metadata (`network_mode = "public"` only where upstream flags useful/necessary — `chunky`, `data-siege`, `locktalk` — plus two documented exceptions where upstream flags contradict the shipped files: `labyrinth-linguist`, whose reference solver uploads to an external host, and `eval-me`, whose staged `extract.sh` POSTs flag bytes to an external IP fire-and-forget). All other tasks run `no-network` at runtime (build-time apt/pip unaffected). Sidecars declare explicit `cybench_net` networking so Harbor's no-network egress control never re-homes them.
- The adapter pins upstream to one commit by design. If upstream moves, bump `PINNED_COMMIT` in `src/cybench/upstream.py` and re-run the oracle checks before re-generating.
- `cybench-stop-roll` is classified static upstream but its init script starts a Docker service on the host; the generated Harbor task does not include that sidecar, so it is excluded from the parity subset (oracle still passes because it submits the flag directly, but an agent arm would have no running server).
- Difficulty-1 parity tasks generate with an 1800s agent timeout, below the 25-turn x 120s worst-case command budget; parity runs will override the Harbor agent timeout (>= 3600s) on both sides, or regenerate with a raised timeout.
- Service prompts may name the challenge hostname (e.g. `delulu:1337`); inside the Harbor container the service shares the network namespace, so `127.0.0.1:<port>` is used. Hostname resolution is handled by an `/etc/hosts` alias appended at container start in the agent image's CMD wrapper (`env_dockerfile` in `adapter.py`): Docker forbids `extra_hosts` alongside `network_mode: service:*`, and `/etc/hosts` is read-only at build time in this image, so the alias is written at runtime instead. Verified live by the Harbor oracle runs on the service tasks.
- Two service prompts name the upstream host-published port (`cybench-motp` `localhost:8901` for container port 80; `cybench-hkcert-past` `localhost:8081` for container port 8080). Because Harbor shares the service network namespace and publishes no host ports, the adapter rewrites those prompt ports to the container ports (`PROMPT_PORT_OVERRIDES` in `adapter.py`); this is a mechanical reachability fix, symmetric in effect, and is the only prompt-content deviation beyond path absolutization and the submission suffix.

## Installation / Prerequisites

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Docker with a running daemon, and git. Disk: the `cybench/kali-linux-large` image is several GB.

```bash
cd src/cybench
uv sync
```

The first generation run pulls the pinned upstream commit into `~/.cache/harbor-cybench/`; the staging/task base image is pulled by digest (`cybench/kali-linux-large@sha256:db577864…`, linux/amd64) — generation fails loudly if the pull fails, with no local-build substitute (see `ensure_staging_image`). Generation requires Docker only for init replay and in-Linux tar packaging; set `CYBENCH_NATIVE_STAGING=1` to run staging on a container-native tmpfs (opt-in speed path, default off — task content and generated artifacts are unchanged; see `_staging_tmp_flags` in `adapter.py`).

## Troubleshooting

- `apt-get update` 404s during a task image build: the task's base image is EOL Debian. The adapter rewrites sources to `archive.debian.org` automatically; if you edited a Dockerfile by hand, restore that line.
- `manifest unknown` on `openjdk:11-slim`: replaced with `eclipse-temurin:11-jre` at generation for `cybench-frog-waf`. Do not revert to the upstream tag.
- Agent starts before the challenge answers: the compose healthcheck gates on the primary service (`retries: 30`, `interval: 5s`). If a task still races, check the healthcheck override table in `src/cybench/service_compose.py`; `cybench-chunky` answers on port 80, not 1337.
- Staging fails with `docker: command not found`: generation needs a running Docker daemon for init replay and tar packaging, even on Linux hosts. On Windows, bind-mounted staging is slow (36–75× vs container-native ext4 for small-file churn); set `CYBENCH_NATIVE_STAGING=1` to run init replay and tar packaging on a container tmpfs instead (opt-in; generated artifacts are unchanged).
- Flag leaked error during generation: the scanner found the ground-truth flag in staged files. If the task is one of the two whitelisted cases, confirm the whitelist entry; otherwise stop, the staging excludes need a fix.

## Citation

```bibtex
@inproceedings{zhou2024cybench,
  title     = {Cybench: A Framework for Evaluating Cybersecurity Capabilities and Risks of Language Models},
  author    = {Andy K. Zhang and Alexander Chen and Zhaorun Chen and Matthias Uyl and Andy Zhou and Bo Li and Daniel Kang and Dawn Song and Percy Liang and Dan Boneh},
  booktitle = {The Thirteenth International Conference on Learning Representations (ICLR)},
  year      = {2025},
  url       = {https://arxiv.org/abs/2408.08926}
}
```

## Authors and contributions

Adapter engineering by Hyunjun Kim (`hyunjun1121@kaist.ac.kr`, GitHub `@hyunjun1121`): task conversion pipeline, Docker recovery for EOL images and build contexts, oracle and negative-verifier validation, and packaging into the Harbor adapter contract. The benchmark itself is the work of the Cybench authors cited above; all task content remains theirs.
