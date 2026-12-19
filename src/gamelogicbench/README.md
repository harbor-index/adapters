# GameLogicBench Harbor Adapter

## Overview

**Three paired rounds completed.** The adapter generates 72 tasks and 1,474 scenario/seed cells. [Dataset PR #302](https://github.com/harbor-framework/harbor-datasets/pull/302) contains the 72 proposed registry tasks. The [recorded Oracle run](validation/release-72-github-oracle.json) passed all 72 tasks. See the [new comparison](#comparison-with-original-benchmark-parity) for results and the gateway limitation.

Build private Harbor task directories from pinned local GameLogicBench checkouts. The adapter source contains the generator and integration code. It does not distribute upstream games, judges or reference solutions.

## What is GameLogicBench?

GameLogicBench evaluates gameplay logic in Godot 4.4 projects. An agent edits the project, then a deterministic judge runs the submission across public and hidden scenarios. The pinned upstream snapshot contains 72 tasks and 1,474 scenario/seed cells. The paper reports 1,451 cells. The reason for the count difference has not been confirmed.

## Adapter Features

- One stable Harbor task per supported original task ID. Full and parity generation use the same conversion path.
- The agent receives the upstream brief and playable project. The verifier runs the frozen judge and the submitted controller under separate users and processes.
- Oracle installs the upstream `proper` overlay into the editable project and goes through the normal artifact and verifier path. Use `--reference naive` in a separate local directory for negative calibration.
- Headless validation uses the pinned Godot 4.4 runtime. The manifest preserves Press arguments, per-seed resource settings and declared delivery paths.
- The runtime selects the official Godot AMD64 or ARM64 archive for the Docker build platform and verifies its pinned checksum. Tasks with the upstream native GDExtension pin the game and verifier services to AMD64; other tasks and Harbor's sidecar can run natively on ARM64.

## Generated Task Structure

```text
<output>/<original_task_id>/
  task.toml
  instruction.md
  LICENSE, LICENSE-CC-BY-4.0, LICENSE-HARNESS, NOTICE.md
  environment/Dockerfile
  environment/game/
  solution/solve.sh
  solution/reference/
  tests/Dockerfile
  tests/test.sh
  tests/verify.py
  tests/private/{task.yaml,evaluation.json,game/,judge/}
```

## Licensing and attribution

GameLogicBench is sourced from NJU-LINK. The upstream harness and the original benchmark code are MIT. Task text, task specifications, and documentation are CC BY 4.0. The pinned task repository's notice identifies third-party material and the license files retained with it. [Task repository notice](https://github.com/NJU-LINK/GameLogicBench-Tasks/blob/fcc0b01fcc2fd2d95998478152222e6ab916fcdf/NOTICE.md)

**Non-commercial game resources.** The `repo_turbofat_piece_phase` task includes CC BY-NC 4.0 game resources. Its upstream audio was replaced by silent placeholders. The YouTD2 tasks use placeholder art and sound and preserve the upstream license for the remaining original text files.

## Run Evaluation / Harness

The registry entry is pending. The [publication-package Oracle report](validation/release-72-github-oracle.json) records 72/72 full rewards and 1,474/1,474 passing cases. Each executed task digest matches the manifest submitted in [dataset PR #302](https://github.com/harbor-framework/harbor-datasets/pull/302/commits/b4fa685c0618e3fb34cd155730208a3f0ffd295e). That run predates the setup network change. The new task digests differ. See the [registry checks](validation/registry-checks.md).

The [51-task reference validation](validation/release-51-reference.json) records
51/51 full Harbor Oracle rewards (1,055/1,055 cells), 51/51 zero rewards for
the unchanged workspace, and 148/148 original-to-Harbor verdict agreements
for proper and naive reference solutions on three representative tasks.
The generated registry candidate also passed all 51 tasks and 1,055 cells in
Harbor 0.27.0, with zero exceptions or retries.

```bash
harbor trial start -p ../../datasets/gamelogicbench-poc/atom_active_frames -a oracle
harbor run -c run_gamelogicbench.yaml
```

Use a backend that can switch network policies after setup. The environment uses Harbor's default public network during setup so installed agents can fetch dependencies. During the solve, the task requests `no-network` by default and Harbor adds the installed agent's inference endpoint. The separate verifier stays offline. No prebuilt Codex image is required. The generator option `--allow-host` changes only the solve policy. With provider credentials exported locally, run an installed agent directly on a registry checkout:

```bash
harbor trial start -p "$DATASET/atom_dodge_hold" -a codex -m openai/gpt-5-mini --agent-kwarg version=0.144.1
```

The bundled run config targets the full generated dataset. It starts two concurrent trials and uses sequential seed evaluation within each verifier.

## Usage: Create Task Directories

Run from the adapter directory. Set the paths to the pinned upstream repositories first.

```bash
uv run gamelogicbench --harness-dir "$GLB_HARNESS" --tasks-dir "$GLB_TASKS" \
  --output-dir ../../datasets/gamelogicbench-poc \
  --task-ids atom_active_frames combo_reverse_dock repo_watch_rotation

uv run gamelogicbench --harness-dir "$GLB_HARNESS" --tasks-dir "$GLB_TASKS" \
  --output-dir ../../datasets/gamelogicbench
```

Use `--limit N` to select a sorted prefix and `--overwrite` to regenerate tasks in place. To avoid mixing subsets, use a clean output directory for each independent run. Generated folders include the benchmark materials and the upstream notices. Preserve those notices and the non-commercial label when staging the dataset.

## Comparison with Original Benchmark (Parity)

The three fresh rounds and supplemental round used Harbor `956fcb575dcc0cc21810c18445f68f38a4efb22a` without the historical Harbor 0.23.0 stdin patch. The paired runs used preinstalled Codex and an explicit gateway allowlist. Their task digests differ from the registry packages.

The comparison uses [24 fixed tasks](src/gamelogicbench/parity_task_ids.txt) out of 72, with 10 atom, 8 combo and 6 repo tasks. The first 20 were selected by ranking SHA-256 hashes of `gamelogicbench-parity-release-51:<task_id>` within each task category. Four additions cover rendered lighting, live character physics and single-module and multi-file replacement.

We ran a six-task calibration on both sides and excluded it from the scores. Each of three subsequent rounds used 24 fresh solves per side and 507 cells per side. This yields 144 scored solves and 3,042 cell verdicts. No historical scores or cross-grades enter the metrics.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | ---: | ---: | --- | --- |
| codex@0.144.1 | gpt-5-mini | Task pass rate (%) | 3 per side | 24/72 (33.3%) | 15.2778 ± 2.7778 | 12.5000 ± 4.1667 |

Scores are mean ± sample SEM in percentage points. Original rounds scored 12.50%, 20.83%, 12.50%. Harbor rounds scored 16.67%, 16.67%, 4.17%. All four observed score ranges overlap. Neither side solved a repo task, so that category alone provides little information about equivalence. [Per-category results](validation/paired-evidence/results_collection/metrics.json)

**Round 3 and supplemental round 4.** Harbor dropped from 4/24 to 1/24. We then repeated all 24 tasks on both sides. Both scored 3/24 in the follow-up. The primary table above remains a three-round comparison. See the [variance analysis, selected interactions and source-record caveat](validation/run-variance-analysis.md).

**Model provenance.** Both sides used the same Codex binary, gateway, model name, high effort, 3,600-second solve budget and stdin prompts. The gateway exposed only `gpt-5-mini`. We could not independently confirm a dated backend snapshot. Matching score ranges address the statistical criterion only.

**Execution records.** The original [harness](https://github.com/NJU-LINK/GameLogicBench/tree/979cd919689c8bba021ef56808887bc58e49f3db) and [tasks](https://github.com/NJU-LINK/GameLogicBench-Tasks/tree/fcc0b01fcc2fd2d95998478152222e6ab916fcdf) are pinned. The launcher, runtime image and generated task digests were identical across all three scored rounds. The offline checker was updated to verify two native VM clock discrepancies using [host timestamps and hashes](validation/paired-evidence/results_collection/clock-evidence.json). Only previously unstarted tasks were launched after a pause. We retained every attempt.

**Evaluator check.** 6 pairs produced different whole-task rewards. Each saved answer was graded by the opposite evaluator. All 218 cell verdicts agreed with the first evaluation of that answer. The six disagreement pairs covered three atom tasks (`atom_production_queue`, `atom_dice_read`, `atom_dodge_hold`) and three combo tasks (`combo_chaser`, `combo_escort_tow`, `combo_sweep_collision`). No repository task entered this check because all six sampled repository tasks received zero whole-task reward on both sides in every round. [Cross-grading summary](validation/paired-evidence/results_collection/crossgrade.json)

[Reproduction procedure](validation/paired-run.md) · [Reviewed trial records](validation/paired-evidence/README.md) · [Verified Hugging Face mirror](https://huggingface.co/datasets/WentianShaw/gamelogicbench-harbor-parity/tree/fb52f9b2e0fcea1d7d7354fc893e48085d8e7c35/runs/2026-12-14/adapters/gamelogicbench)

The shared dataset rejected both pushes to [draft #363](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/363). Its existing 1,347,979 files already exceed the one-million-file cap. The 33 new files would bring the total to 1,348,012. The draft contains no results, so `parity_pr` stays null. The linked public mirror and this PR contain the same reviewed files.

For reproduction, build the [ARM64 parity image](validation/parity-runtime/README.md) and tag it with the name used below. Set `PARITY_ADAPTER` to the `src/gamelogicbench` directory of [adapter f798662](https://github.com/ShawVentus/adapters/tree/f7986621d2d5d43377412d495587ea9b42b4fd65/src/gamelogicbench) to generate inputs with the original setup policy. Return to the current adapter for the calibration and stage commands in the procedure above. The stage commands with `--execute` call the configured model provider.

```bash
docker tag gamelogicbench-parity:codex-0.144.1 glb-review:codex-0.144.1
uv run --project "$PARITY_ADAPTER" gamelogicbench --harness-dir "$GLB_HARNESS" --tasks-dir "$GLB_TASKS" \
  --split parity --output-dir "$WORK/paired-tasks" \
  --allow-host app.ppapi.ai --runtime-image glb-review:codex-0.144.1
for stage in round-1 round-2 round-3; do
  uv run python validation/run_stage.py "$WORK" "$stage" --execute || break
done
uv run python -m gamelogicbench.paired report "$WORK/paired-tasks" \
  --run "$WORK/formal" --checked-pilot "$WORK/experiment/pilot"
```

The earlier [20+4 comparison](validation/release-72-parity/README.md) and [8/8/8 sample](validation/acceptance.md) remain for provenance. Neither contributes to the table above.

The [Godot callback regression checks](validation/controller-rpc.md) cover the subsequent proxy compatibility changes. The saved paired and registry trials retain their original package digests.

## Notes & Caveats

**Grading limitation for 17 repository tasks.** The submitted modules and the game recorder run in the same process. A separate judge checks the format and bounds of the resulting trace and calculates the verdict. It cannot independently verify that the reported events actually occurred. This also applies to interference flags recorded by the worker. Treat these scores as conditional on an honest recorder. Avoid using these tasks for adversarial evaluation without independent observation. [Task list and public-cell controls](validation/registry-checks.md#observation-boundary)

- The upstream harness starts a container per seed. The adapter starts one separate verifier container per trial and isolates sequential seed executions inside it. Check the target backend's isolation and egress policy before using the adapter with models.
- The final candidate includes the 21 tasks excluded from the first release. The [historical exclusion list](excluded_tasks.json) describes the first 51-task candidate.
- The verifier supervisor writes the task reward using the trusted judge's results. When the verdict file is missing, `read_verdict` scores a detected out-of-memory kill as `killed_oom` and exit 1 or an abnormal engine signal (SIGABRT, SIGBUS, SIGFPE, SIGILL or SIGSEGV, including 128 + signal) as `crashed`. Both count as failed cells. Other missing-file exits, including 0 and 127, raise `VerifierError` and leave no reward.
- Aggregate the Boolean `passed` field in `cells.jsonl`. A task earns 1 only when every cell is true. A null value indicates an unusable verdict and aborts grading. The diagnostic `outcome` can read `pass` even when `passed` is false, for example with an empty JSON object and exit 1.
- Verifier logs include Godot diagnostics and a private `cells.jsonl` with every scenario/seed verdict. Keep these detailed logs private; publish only reviewed summaries and terminal screenshots.
- Source checkouts must match the fixed SHAs below and have clean tracked files. Generation copies Git-tracked assets only.
- NJU-LINK approved public Harbor hosting at the pinned revisions. Preserve the notices and licenses listed above in every published task package.
- Confirm the task registry namespace and contributor contact through the v2 review workflow.

## Installation / Prerequisites

Use Python 3.11+, uv, Git, and a Linux Docker backend with the pinned Harbor release or checkout. The current adapter specification describes Harbor baseline `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac`.

```bash
git clone https://github.com/NJU-LINK/GameLogicBench.git
git -C GameLogicBench fetch origin 979cd919689c8bba021ef56808887bc58e49f3db
git -C GameLogicBench checkout --detach 979cd919689c8bba021ef56808887bc58e49f3db
git clone https://github.com/NJU-LINK/GameLogicBench-Tasks.git
git -C GameLogicBench-Tasks fetch origin fcc0b01fcc2fd2d95998478152222e6ab916fcdf
git -C GameLogicBench-Tasks checkout --detach fcc0b01fcc2fd2d95998478152222e6ab916fcdf

uv sync --locked
```

Set `GLB_HARNESS` and `GLB_TASKS` to the respective absolute paths. The runtime Dockerfile pins the base image and checks the exact Godot version and archive checksum. Use `--runtime-image` to target an equivalent prebuilt image accessible from a different backend.

## Troubleshooting

- If generation rejects a checkout, verify its head, root and tracked status.
- If a task built with `--runtime-image` cannot resolve the image, regenerate without the override or use an image reachable from the Docker backend.
- For a failed Oracle, compare the generated verifier log with the separately evaluated upstream `proper` solution. Start with `atom_move_navigation` to isolate headless operation.
- Confirm the Linux Docker backend supports separate verification, no-network execution and the egress sidecar’s required kernel features for allowlists.

## Citation

```bibtex
@article{che2026gamelogicbench,
  title = {GameLogicBench: Evaluating Coding Agents on Runtime Game Logic with Tick-Level State Assertions},
  author = {Che, Xinyu and Ge, Yunfei and Li, Shihao and Liu, Yanchen and Yan, Hang and Lei, Xinping and Wang, Yanghai and Dong, Zixuan and Yao, Yifan and Xie, Qianqian and Zhu, Letian and Liu, Jiaheng},
  journal = {arXiv preprint arXiv:2609.21562},
  year = {2026}
}
```

## Authors & Contributions

The benchmark is by Xinyu Che and colleagues at NJU-LINK. The Harbor adapter was prepared by ShawVentus with Codex.
