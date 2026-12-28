# Inventory and native replay checks

From the adapter directory, set `ROBOWILD_CHECKOUT` to the pinned RoboWild checkout. The following command rebuilds `src/robowild/tasks.json` and writes a separate inventory for auditing native replays.

```bash
uv run --no-project --with pyyaml python offline/catalog.py \
  --source "$ROBOWILD_CHECKOUT/source/robowild/robowild/tasks/robowild" \
  --cross-embodiment "$ROBOWILD_CHECKOUT/cross_embodiment_tasks.csv" \
  --output /tmp/catalog.json
```

Pass completed replay directories to the audit command. Use one run per task and robot. Unverified setups remain visible in the CSV.

```bash
python3 offline/coverage_report.py /tmp/catalog.json /tmp/coverage.csv /tmp/keychain-replay
```

Use `offline/import_native.py` to import a reviewed, successful replay. The manifest records the SHA-256 digest and executed action count. Harbor verification is a separate check described in the [adapter README](../README.md#pr-verification).
