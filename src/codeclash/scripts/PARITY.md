# Summarizing a matched CodeClash cohort

The [local verification record](../validation/grading-boundary-update.json) identifies the arena implementations tested and the remaining grading limitations.

## Running original CodeClash

Use the pinned native checkout and native Python environment. The launcher calls the upstream PvP command and applies the same BattleSnake player containers or CoreWar source validation used by Harbor. For an offline check, pass an upstream fixture and a new output directory.

```bash
"$CODECLASH_NATIVE_PYTHON" scripts/original_preflight.py \
  --upstream-repo "$CODECLASH_UPSTREAM_REPO" \
  --config "$CODECLASH_UPSTREAM_REPO/configs/test/corewar.yaml" \
  --rounds 1 --sims-per-round 1 --output-dir /tmp/codeclash-corewar-check
```

The BattleSnake fixture is `configs/test/battlesnake_pvp_test.yaml`. The offline mode accepts dummy players and deterministic Mini players.

For the proposed model comparison, prepare one native config per arena. Pass each config to the original launcher with `--real-models` and to Harbor's benchmark task generator with `--config`. Put both players' model IDs, prompts and budgets in the shared config. This launcher uses native Mini with `codeclash.agents.mini_anthropic_model.AnthropicModel`, which requires an Anthropic Messages-compatible endpoint. Set `base_url_env` and `api_key_env` to the names of the host environment variables supplied for the run. Project endpoint access, the execution platform and real-model scores remain unverified.

## Comparing runs

`summarize_parity.py` is an offline evidence checker and descriptive statistics CLI. It does not launch models, establish a winning oracle, approve the experiment, or write the repository's official `parity_experiment.json`. Hashes bind producer reports and detect subsequent changes; they do not independently authenticate a model provider or tournament.

Start from `../validation/parity-manifest.example.json`. Every example attempt is `not_run`: it contains no results. After approved runs exist, fill the source/image identities and evidence references from the retained artifacts. Keep all planned slots, including failed attempts. Canary rows use `phase: "canary"` and are excluded from statistics.

From the adapter directory:

```bash
python scripts/summarize_parity.py --manifest /absolute/path/cohort-manifest.json --output /absolute/path/cohort-analysis.json
```

The output must be new. Exit 0 means a complete set of internally consistent real-model observations; exit 2 means the planned cohort contains `failed` or `not_run` attempts, so no group statistics are emitted. Invalid, missing, or mismatched evidence raises an error. Sample SEM is `sample_stdev(tournament_scores) / sqrt(number_of_tournaments)`. Overlap of the mean ± SEM intervals is descriptive, not an equivalence test or acceptance decision.

For each arena, `observed_range` gives the minimum and maximum tournament score on each harness. `observed_ranges_overlap` is true when those two closed ranges intersect, including at a shared endpoint. `paired_repeat_mse` is the mean of `(original_score[r] - harbor_score[r]) ** 2` over the planned repeat numbers for that arena. Each pair uses the same integer repeat number from the manifest, regardless of row order. The [contribution guide](https://www.harbor-index.org/contribute) uses the observed run-score ranges to assess a match.

## Manifest

Top-level fields are `schema_version: 1`, `arenas`, `repeats_per_harness` (at least 2), `metric_player` (one fixed native player name), `upstream_commit`, `source_sha256` (the frozen common source-file digest map), `images` (per-arena `image_id` and workspace `source_commit`), and `runs`.

Each run has a unique `run_id`, `phase`, `arena`, `harness` (`original` or `harbor`), `repeat`, and `status` (`completed`, `failed`, or `not_run`). A failed run also records `failure`; retain its logs. The cohort must contain exactly one slot for each arena × harness × repeat. Missing slots, replacements under duplicate repeat numbers, and duplicate tournament evidence are rejected.

For a completed run, `evidence` contains `{ "path": "relative/to/manifest.json", "sha256": "file-bytes-sha256" }` references for:

| Key | Required evidence |
|---|---|
| `native_config` | Complete effective native JSON config, including identical prompts, model settings and explicit initialization defaults on both harnesses. Currently supports native Mini with `codeclash.agents.mini_anthropic_model.AnthropicModel`. |
| `metadata` | Native `metadata.json`: full config, tournament ID, baseline and every edit round, per-player validity/raw scores, and native `agents[].agent_stats` API-call counts. |
| `execution` | Host execution report described below. |
| `provider_ledger` | Shared accounting ledger described below. |
| `provenance` | Native source/image/run identity described below. |
| `verification` | Harbor's actual `verifier/verification.json`, only for Harbor runs. |

The host `execution` report must contain `run_id`, `native_run_id`, `harness`, `arena`, `returncode: 0`, `timed_out: false`, `all_owned_containers_absent: true`, `upstream_commit`, `source_sha256`, `plan_sha256`, `image_id`, `metadata_tournament_id`, and `provider_request_numbers`. Its `evidence_sha256` map binds the `native_config`, `metadata`, and `provenance` file bytes, plus `verification` for Harbor. Generate these fields from actual retained output; do not fill unknown or failed checks with expected values.

The provider ledger has `plan_sha256` and a `requests` array. Each completed generation record needs `run_id`, unique integer `number`, unique nonempty `response_id`, exact `model`, `status: "completed"`, positive integer `actual_nanodollars`, and integer nonnegative usage fields `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`. Output tokens must be positive. The model-keyed request counts must equal the native per-player/per-round `api_calls` totals. Missing, uncertain, duplicated or mismatched usage cannot produce a complete report. The accounting ledger can settle costs even when native action parsing fails; every failure remains part of the cohort record.

`provenance` must bind `run_id` to execution's `native_run_id`, plus `arena`, `upstream_commit`, `image_id`, and `effective_config_sha256` (SHA256 of JSON serialized with sorted keys, compact separators, and no NaN). For Harbor, use its existing `provenance.json`; the workspace commit is `image_labels["org.codeclash.workspace-revision"]`. For original CodeClash, the independent host packaging report must supply `source_commit` from inspected owned-container records. Preserve that packaging report and its source checks alongside the original CLI logs.

Harbor verification must say `status: "verified"`, `diagnostic_only: false`, the correct arena/player names/edit rounds, and `baseline_in_metric: false`. Its round winners/raw scores must agree with native metadata, and its fixed player's mean tertiary reward must agree with the independently calculated value.

A native tie involving invalid submissions remains a tie in these descriptive scores and is listed under invalid submissions. It is never presented as oracle success. Baseline round 0 and the opposing player's average are excluded from the primary metric.
