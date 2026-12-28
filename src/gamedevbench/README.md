# GameDevBench → Harbor Adapter

## Overview

This adapter converts all **333 tasks** in Wayne Chi and colleagues’ GameDevBench into Harbor tasks. Each task pairs a starter Godot project from `tasks/` with a reference project from `tasks_gt/`. Using Harbor `0.28.0` and the unmodified public task Dockerfiles under default Docker security (`Seccomp=2`), the Harbor oracle passed **333/333**, and paired 30-task evaluation averaged **77.78% ± 1.11 pp** (Original) and **74.44% ± 2.22 pp** (Harbor). [Original repository](https://github.com/waynchi/gamedevbench) · [Adapted revision](https://github.com/waynchi/gamedevbench/tree/54589a477d6c1a15255707a861db6b01126797aa)

## What is GameDevBench?

An agent edits an existing Godot game to satisfy a natural-language request derived from a tutorial. Tasks cover 2D and 3D graphics, animation, user interfaces and gameplay logic. The submitted work can include scenes, GDScript, shaders and visual assets. An executable Godot test grades the resulting project. Each task earns 0 or 1, and the benchmark score is the fraction of tasks passed. [Project and leaderboard](https://waynechi.com/gamedevbench/) · [Paper](https://arxiv.org/abs/2602.11103)

## Adapter Features

| Harbor component | GameDevBench source and behavior |
| --- | --- |
| Agent workspace | The adapter generates the prompt with upstream `create_task_prompt`, applies the upstream file filter to the starter project, uses a clean neutral Debian/Godot `4.4.1` image with pinned `Pillow 12.1.1` and `PyYAML 6.0.3` on system `PATH` (without any upstream benchmark metadata, `.agents/`, or grader source), and pre-imports `/workspace` with `godot --headless --import --quit` during image build to match upstream sandbox setup. The agent edits the project in `/workspace`. |
| Verifier | Harbor transfers the finished workspace to a separate offline container (`Seccomp=2`, zero host security overrides) containing the isolated upstream verifier runtime under `/opt/gamedevbench`. The verifier checks reserved paths for file/directory/symlink collisions before overlaying official tests, injects a fresh 128-bit cryptographic per-run pass token into `scripts/test.gd`, checks formal test hashes, protects `/logs/verifier`, `/tests`, and `/tests/payload` as `root` (`0700`), protects formal parent directories with `root:nogroup` (`01775` sticky bit) and formal files as `root:root` (`0444`), runs Godot `4.4.1` as unprivileged user `nobody` (UID 65534), re-checks formal hashes and `os.lstat` invariants, runs upstream `_assert_safe_solver_workspace` post-validation, and requires the unique per-run pass token without conflicting markers. |
| Oracle | Harbor installs the reference project from `tasks_gt/` into the workspace and grades it with the same formal tests from `tasks/`. Four reference projects include documented compatibility adjustments. |

## Generated Task Structure

```text
datasets/gamedevbench/
├── dataset.toml
├── generation_manifest.json
└── gamedevbench-task-0002/
    ├── task.toml
    ├── instruction.md
    ├── source_manifest.json
    ├── environment/project-task_0002/       # Agent’s starter project
    ├── environment/Dockerfile               # Neutral agent image (zero grader source)
    ├── solution/solve.sh
    ├── solution/project/                    # Oracle reference project
    ├── tests/runtime/                       # Verifier-only upstream runtime
    ├── tests/test.sh
    ├── tests/verify.py
    ├── tests/Dockerfile
    └── tests/payload-task_0002/official/    # Upstream formal tests
```

The dataset manifest records the upstream revision and task list. Each task’s source manifest records the starter and reference archive hashes, formal test hashes and compatibility settings.

## Run Evaluation / Harness

From the adapters repository root, run the oracle on the generated tasks:

    harbor run -p datasets/gamedevbench -a oracle -n 16 --max-retries 0

To run an installed agent from the public image, supply the model API host via `--allow-agent-host`:

    harbor run -p datasets/gamedevbench -a codex -m openai/gpt-6.1-sol --ak version=0.171.0 --allow-agent-host api.openai.com -n 3 --max-retries 0

Harbor allows network access during agent setup so it can install the selected agent. During execution, `[agent]` uses `network_mode = "allowlist"` (`allowed_hosts = []`), restricting network access to hosts passed via `--allow-agent-host`, while the separate verifier stays offline. Harbor allows 600 seconds for agent execution, 1,320 seconds for verification (including project import and testing), and 3,600 seconds for public Docker environment builds. Each environment requests two CPUs and 4 GiB of memory. [Example job configuration](run_gamedevbench.yaml) · [Dataset registration PR](https://github.com/harbor-framework/harbor-datasets/pull/319)

### Oracle validation

| Docker runtime | Tasks passed | Execution errors |
| --- | ---: | ---: |
| Public Dockerfiles, standard default Docker (Harbor 0.28.0) | 333/333 | 0 |

All 333 unmodified public tasks ran on Harbor `0.28.0` under default Docker security (`Seccomp=2`, zero host overrides), scoring reward **1.0** on every task with 0 execution errors, 333/333 matching payload/runtime formal test hashes and `01775`/`0444` `lstat` invariants, and 333/333 passing post-validation workspace safety checks. Hardened controls on the same template verified clean neutral agent images (`Pillow 12.1.1`, `PyYAML 6.0.3`, zero benchmark metadata/grader source), headless (`task_0006`), display (`task_0030`), case-alias (`task_0052`), and legitimate autoload (`task_0064`) oracle `1.0`, unmodified starter `0.0`, unreadable official `test.gd` raising `PermissionError` / `RewardFileNotFoundError` without writing a reward file, reserved-path type collision (`task_config.json/` directory) rejected cleanly (`0.0`), 5-vector tamper/spoof autoload rejected (`0.0`, `formal_invariants_match=true`), pre-test `VALIDATION_PASSED` + `get_tree().quit(0)` autoload spoof rejected by the per-run pass token (`0.0`), runtime symlink creation caught by the post-validation workspace check (`0.0`), Codex and Claude Code dummy-key setup reaching HTTP 401, and a 3-task live `codex@0.171.0` (`gpt-6.1-sol`, xhigh) smoke (`0006`, `0030`, `0172`) passing `3/3` (`1.0`, `0` `PIL` misses). [Run summary](docs/oracle-summary.json) · [Oracle & control evidence](https://huggingface.co/datasets/TianshiXu/gamedevbench-parity-experiments/tree/7830f5366c5fc5ea39f19dd43e50e942d2c3f8be/adapters/gamedevbench/oracle/public-docker-hardened-2026-12-21)

## Usage: Create Task Directories

Run these commands from the **adapters repository root**. Replace `/path/to/gamedevbench` with the pinned upstream checkout. For all 333 tasks:

    uv run --frozen --project src/gamedevbench gamedevbench --source-dir /path/to/gamedevbench --output-dir datasets/gamedevbench

For the same 30 tasks used in the parity experiment:

    uv run --frozen --project src/gamedevbench gamedevbench --source-dir /path/to/gamedevbench --split parity --output-dir datasets/gamedevbench-parity

Use `--task-ids task_0002` for a single task, or `--limit N` for the first N tasks. The public Docker recipe is the default. Use `--runtime-image` to supply a prebuilt shared runtime. See `gamedevbench --help` for the full CLI.

## Comparison with Original Benchmark (Parity)

Both runners used Codex `0.171.0`, model ID `gpt-6.1-sol`, `xhigh` reasoning effort, disabled web search, disabled multi-agent features, disabled request compression, `supports_websockets = false`, concurrency `3`, and a 600-second agent timeout on Docker with ModelRouter, under the same symmetric outcome-independent transport-retry rule (max 2 retries on confirmed non-timeout `exit code 1` gateway errors; timeouts and clean `0` scores are never retried). Harbor used its built-in Codex agent (`Harbor 0.28.0`, unmodified public Dockerfiles, `--allow-agent-host <modelrouter-host>` only) and the original benchmark used its upstream Codex runner wrapped with [`docs/parity-reproduce/original_case_alias.py`](docs/parity-reproduce/original_case_alias.py) (`web_search = disabled`, `configuration.provider_hosts = []`).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| Codex 0.171.0 | GPT-6.1 Sol (xhigh) | pass@1, mean ± sample SEM | 3 per runner | 30/333 (9.01%) | 77.78% ± 1.11 pp | 74.44% ± 2.22 pp |

The original runner passed **23, 23 and 24** tasks across three independent runs (`70/90` trials on both Attempt-1 and merged outcomes; 1 symmetric transport retry on Run 1 `task_0229`, which scored `0`). Harbor passed **23, 21 and 23** (`67/90` trials; `0` retries, `0` exceptions, `0` timeouts, `0` `PIL` misses). Both runners’ run-score ranges overlap (`[76.67%, 80.00%]` vs `[70.00%, 76.67%]`), `27/30` tasks have identical pass counts, and all 90 Harbor trials passed formal test hash, `01775`/`0444` `lstat` invariant, and `harbor-separate-container` isolation checks. Scanning all 90 archived Original trials confirms `0` accesses to `docs.godotengine.org`, and scanning all 90 Harbor trials confirms `0` accesses to grader source files or conflicting markers; therefore, separating the grader runtime out of the agent image and tightening verifier pass-token checks preserves full parity equivalence without requiring a re-run. [Experiment metadata](parity_experiment.json) · [Per-task results](https://huggingface.co/datasets/TianshiXu/gamedevbench-parity-experiments/blob/ace2da05578b16685ed9668ee0da116af39dcff1/adapters/gamedevbench/parity/public-docker-aligned-2026-12-17/paired_tasks.csv) · [Parity evidence & reproduction](https://huggingface.co/datasets/TianshiXu/gamedevbench-parity-experiments/tree/ace2da05578b16685ed9668ee0da116af39dcff1/adapters/gamedevbench/parity/public-docker-aligned-2026-12-17)

**Sample selection.** The 30-task sample was fixed before inference. It includes both tasks requiring display configuration on Linux (`0030`, `0059`), one task requiring a display upstream (`0072`), 12 headless variants and 15 other headless tasks, ranked by a hash of the pinned revision and task ID with at most one task per variant lineage and three per source repository. [Parity manifest](src/gamedevbench/tasks.parity30.yaml)

**Reproduction.** All sanitized parity configurations live in [`docs/parity-reproduce/`](docs/parity-reproduce/) (and in the pinned HF mirror under `reproduce/`). Generate the 30-task parity split with `--split parity` and invoke Harbor using [`docs/parity-reproduce/harbor-parity-config.yaml`](docs/parity-reproduce/harbor-parity-config.yaml), paired against [`docs/parity-reproduce/original_invocation.md`](docs/parity-reproduce/original_invocation.md) and [`docs/parity-reproduce/original_case_alias.py`](docs/parity-reproduce/original_case_alias.py):

```bash
uv run --frozen --project src/gamedevbench gamedevbench --source-dir /path/to/gamedevbench --split parity --output-dir datasets/gamedevbench-parity
harbor run -c src/gamedevbench/docs/parity-reproduce/harbor-parity-config.yaml --allow-agent-host <model-host>
```

## Notes & Caveats

| Affected tasks | Compatibility change |
| --- | --- |
| 0030, 0059 | Enable `xvfb-run` display during validation (`original_requires_display` is `false` upstream; Original parity used upstream `skip_display = false` and both runners scored `3/3` on both tasks). |
| 0051, 0052 | On case-sensitive Linux filesystems, supply a missing scene-name alias during validation: `Main.tscn` resolves to `main.tscn` in 0051, and `player.tscn` resolves to `Player.tscn` in 0052. |
| 0082 | The oracle retains the 15 walk atlas regions and repeats two existing frames on each cyclic run timeline to meet the formal 17-frame check. |
| 0089 | The oracle retains the combined statistics label and adds the individual labels checked by the formal test. |
| 0107 | The oracle defers the shader swap until the tested method is called with the original base materials. |
| 0112 | The oracle places the wall frame on the border of the Background rectangle. |

The last four changes apply only to reference projects. Select `--oracle-profile original` to generate unfiltered references; all profiles use the unmodified upstream formal tests. [Upstream reference PR](https://github.com/waynchi/gamedevbench/pull/16)

- **Clean agent image separation:** Only the isolated `tests/Dockerfile` verifier container receives the upstream `gamedevbench` runtime and grader code under `/opt/gamedevbench`. The agent `environment/Dockerfile` uses a neutral Debian + Godot `4.4.1` + system Python (`Pillow 12.1.1`, `PyYAML 6.0.3`) environment with zero benchmark source or metadata.
- **Verifier isolation, per-run token & invariants:** Grading runs inside Harbor’s separate `no-network` container under Docker default `Seccomp=2` and AppArmor settings. Before overlaying formal files, `verify.py` verifies that no submission entry creates a file/directory/symlink collision on reserved paths (`task_config.json`, formal test paths, case aliases, or ancestor directories). During overlay, `verify.py` injects a fresh 128-bit cryptographic per-run `pass_token` into `scripts/test.gd` (`VALIDATION_PASSED [<token>]`) and verifies both unmodified payload hashes and patched runtime hashes. During validation, `/logs/verifier`, `/tests`, and `/tests/payload` are `root` (`0700`), formal parent directories are `root:nogroup` (`01775` sticky bit), formal files are `root:root` (`0444`), and Godot runs as UID 65534 (`nobody`). Afterwards, `verify.py` unlinks any temporary case-alias symlink, runs upstream `_assert_safe_solver_workspace` post-validation (scoring `0` if Godot created symlinks/special files), and requires exactly one per-run `VALIDATION_PASSED [<token>]` marker and zero `VALIDATION_FAILED` markers. `[autoload]` entries are intentionally allowed because 20 upstream starters already define `[autoload]` and 3 tasks (`task_0064`, `task_0105`, `task_0127`) require registering new autoload singletons; because upstream formal tests still execute inside the submitted project’s Godot process (`nobody` requires read access to `test.gd`), dynamically inspecting `res://scripts/test.gd` at validation time remains a disclosed upstream architectural boundary.
- **Failure classification & platform notes:** Reserved-path collisions and post-validation workspace violations score `0.0`. Unexpected verifier infrastructure errors leave no `reward.txt` so Harbor raises `RewardFileNotFoundError` rather than scoring `0` (requested in review `#6323063857` and confirmed in `#6358538633` / `#6386844233`). [Harbor verifier](https://github.com/harbor-framework/harbor/blob/99218a4611e3bd76e49ce3b5f977e8c8134ad3ac/src/harbor/verifier/verifier.py#L257-L266). Note that `parity_experiment.json` references `harbor-index/adapters/pull/14` where this contribution is hosted, and platform acceptance of the Docker + ModelRouter parity runs was confirmed offline with `@XiangningLin` (awaiting on-thread maintainer sign-off at [parity discussion #323](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/323)).

## Installation / Prerequisites

Task generation requires Python 3.11+, `uv`, Git LFS and the pinned upstream checkout with its task archives materialized. Evaluation requires standard Linux x86-64, Python 3.12+, Harbor `0.28.0`, and Docker with Compose v2 and Buildx under default security settings (no host `seccomp`, AppArmor, or `/proc` overrides). The public Dockerfiles install Godot `4.4.1` and the upstream runtime dependencies.

## Troubleshooting

- **Task archive checksum mismatch.** Check the upstream revision and run `git lfs pull` in that checkout. A Git LFS pointer in place of the ZIP fails the manifest check.
- **Verifier fails during validation or display setup.** Inspect `/logs/verifier/official_result.json` and `/logs/verifier/official_validation.log` for exception details, `outer_security`, and Godot/Xvfb output.
- **Responses gateway without WebSocket support.** When running Codex against a custom OpenAI Responses-compatible gateway that does not support WebSockets, set `supports_websockets = false` in your Codex provider configuration so Codex uses HTTPS directly instead of retrying WebSocket connections.

## Citation

```bibtex
@misc{chi2026gamedevbenchevaluatingagenticcapabilities,
  title={GameDevBench: Evaluating Agentic Capabilities Through Game Development},
  author={Wayne Chi and Yixiong Fang and Arnav Yayavaram and Siddharth Yayavaram and Seth Karten and Qiuhong Anna Wei and Runkun Chen and Alexander Wang and Valerie Chen and Ameet Talwalkar and Chris Donahue},
  year={2026},
  eprint={2602.11103},
  archivePrefix={arXiv},
  primaryClass={cs.AI},
  url={https://arxiv.org/abs/2602.11103}
}
```

## Authors & Contributions

Wayne Chi and colleagues created GameDevBench and released the benchmark under Apache-2.0. Individual task assets retain their upstream attribution. Tianshi Xu (`tianshixu@stu.pku.edu.cn`) contributed the Harbor adapter. [Original benchmark](https://github.com/waynchi/gamedevbench) · [Adapter metadata](adapter_metadata.json)
