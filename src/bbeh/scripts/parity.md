# Checking BBEH Mini run identity

Collect one public profile per repetition from the **effective** launcher configuration and request logs. Keep it outside the directory of 46 raw answer records. Keep credentials and private completions out of these profiles. If a value cannot be established, resolve it before scoring. Do not infer a missing value from the opposite side.

The standalone driver reads the pinned Mini rows and calls OpenHands directly. Harbor starts OpenHands on generated tasks and scores the answer file in a separate verifier. Record the standalone runner commit on the original side and the Harbor version or commit on the Harbor side in `driver_revision`. This is the only intentional version difference. Each side must keep its driver fixed for three runs. Both sides must use the same OpenHands version, provider-qualified model checkpoint and settings.

## Profile format

This example uses synthetic fixture values. Use a public endpoint label that uniquely identifies the deployment, the exact resolved sampling and budget values, and SHA-256 digests of the system prompt and tool definitions. Hash the UTF-8 prompt as sent and serialize the ordered tool definitions with `json.dumps(tools, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`. Use null for reasoning effort only when the parameter is unused.

```json
{
  "side": "original",
  "driver_revision": "b9b9bffb09b2ddf018ace62620106161ae214459",
  "agent": "openhands",
  "agent_version": "0.56.0",
  "model": "openai/example-checkpoint-2026-12-01",
  "settings": {
    "endpoint": "example-deployment",
    "temperature": 0.0,
    "top_p": 1.0,
    "max_output_tokens": 4096,
    "max_iterations": 100,
    "timeout_sec": 900,
    "native_tool_calling": true,
    "system_prompt_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "tools_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "working_dir": "/workspace",
    "reasoning_effort": null
  }
}
```

## Scoring

From `src/bbeh`, use a fresh output directory for each side. Auditing the [six raw runs](https://github.com/shibo769/adapters/blob/b9b9bffb09b2ddf018ace62620106161ae214459/upstream-parity/audit_pairs.py) checks prompt delivery, controller completion and reuse of receipts. Retain those logs. Profiles supply settings absent from individual receipts, including the launcher revision and prompt and tool fingerprints. Scoring cross-checks the recorded model, agent and version for every task, the original prompt digest and execution limits, and Harbor's configured model, agent overrides and timeout. A profile alone cannot attest to the contents of private logs.

```bash
set -eu
mkdir original harbor
uv run --locked bbeh --split parity --list-ids > ids.json
for i in 1 2 3; do
  uv run --locked python scripts/score_run.py original "raw/$i" --source-dir "$BBEH_SOURCE_DIR" --profile "profiles/original-$i.json" > "original/$i.json"
  uv run --locked python scripts/score_run.py harbor "jobs/$i" --profile "profiles/harbor-$i.json" > "harbor/$i.json"
done
uv run --locked python scripts/compare.py original harbor --manifest ids.json
```

Every score file contains `manifest` and `scores`. The manifest includes the profile, pinned upstream revision and sorted task IDs. The separate `--manifest` argument is the expected ID list. The comparison requires the pinned 46 IDs, three matching filenames per side, binary grades and compatible metadata across all six files before computing any statistic. Regenerate legacy score-only files from their raw records.
