# Registry checks after review

## Setup and package identity

This report refers to [dataset commit d5ee302](https://github.com/ShawVentus/harbor-datasets/tree/d5ee30244ba75a6a62283986f764c7d570c5cb8b/datasets/gamelogicbench). The later [controller changes](controller-rpc.md) update verifier files and package digests. The two trial locks below remain tied to d5ee302.

The original [72-task Oracle audit](release-72-github-oracle.json) belongs to dataset commit `b4fa685`. For each of its 72 packages we removed only the two network fields from `[environment]`. We checked both sets of 72 digests against the corresponding manifests and compared 56,363 files from a fresh full generation with the proposed dataset checkout. The task prompts, Dockerfiles, solutions and grading files are unchanged. The original Oracle run remains historical.

The setup baseline now defaults to public, the solve requests no network plus the installed agent's inference endpoint, and the separate verifier has no network. Use a backend with dynamic policy support. Both trials used the dataset checkout directly, with no image substitution or task-level host override. Harbor `956fcb575dcc0cc21810c18445f68f38a4efb22a` installed Codex 0.144.1 at setup. We used `openai/gpt-5-mini`, high reasoning effort and the same gateway as the paired runs. A first setup attempt stopped before inference on both tasks because the local VM lacked a working DNS resolver. After restoring VM DNS we ran each task once with retries disabled.

[Sanitized Harbor trial records](registry-trials.json) retain phase timestamps, model information, task digests from the trial locks, output token counts, rewards and hashes of the private results. We checked each digest against the manifest, each verdict against its cell matrix and each reward against the all-cells rule. No private logs, credentials or hidden inputs are included. These two checks exercise installation through grading and are excluded from parity.

| Registry task | Cells passed | Reward |
| --- | ---: | ---: |
| `nju-link/atom-dodge-hold` | 15/15 | 1 |
| `nju-link/atom-production-queue` | 13/17 | 0 |

## Observation boundary

The submitted modules share the game process with the observation recorder. The isolated judge owns the verdict, but cannot independently authenticate the events reported by that process. This limitation extends to worker-produced interference flags. Do not rely on these 17 tasks for adversarial evaluation without an independent event source.

We tested the boundary on all three public cells of `repo_rts_harvest_engine` in the offline registry verifier image. For each cell we ran the reference overlay and unchanged starter separately. In two further starter runs, a test double read the worker file through the normal file checks, then substituted bytes at the observation reader's return boundary before normalization. The normalizer and judge ran unchanged.

| Input to normalization | Public cells accepted |
| --- | ---: |
| Reference observation | 3/3 |
| Unmodified starter observation | 0/3 |
| Malformed fixture with starter | 0/3 |
| Same-cell reference observation with starter | 3/3 |

[Control outcomes](observation-controls.json) show that valid observations can change a cell verdict independently of the starter's behavior. This is a controlled substitution by the test harness. It does not demonstrate a submission independently producing a passing trace or earning a full reward. No hidden cells were tested in this check. Only this task from the list was sampled in parity. Both sides scored zero on the repository subset. These controls do not change any reported scores.

To repeat the [public controls](public_observation_controls.py), set `DATASET` to the registry checkout's `datasets/gamelogicbench` directory and run from the adapter root. Use the stock task files and keep the diagnostic logs local.

```bash
task="$DATASET/repo_rts_harvest_engine"
docker build -t glb-harvest-check "$task/tests"
docker run --rm --network none --cpus 1 --memory 1536m -e PYTHONPATH=/tests -v "$task:/fixture:ro" -v "$PWD/validation/public_observation_controls.py:/control.py:ro" glb-harvest-check python3 /control.py
```

The following tasks use the observed-cell path in [verify.py](../src/gamelogicbench/task-template/tests/verify.py).

- `repo_abyssal_enemy_engine`
- `repo_amsg_movement_engine`
- `repo_factory_grid_lifeline`
- `repo_ftl_weapon_charge`
- `repo_openrpg_battle_ai`
- `repo_openrpg_status_engine`
- `repo_rts_engagement_chain`
- `repo_rts_harvest_engine`
- `repo_slayrobot_action_stack`
- `repo_slayrobot_deck_ledger`
- `repo_slayrobot_interceptor_chain`
- `repo_turbofat_piece_phase`
- `repo_valley_day_engine`
- `repo_wwii_battle_doctrine`
- `repo_youtd2_attack_cycle`
- `repo_youtd2_buff_aura_engine`
- `repo_youtd2_projectile_engine`
