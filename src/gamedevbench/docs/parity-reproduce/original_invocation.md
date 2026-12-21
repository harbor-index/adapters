# Original Upstream Runner Invocation (Aligned 30×3 Parity)

Both runners used the same pinned upstream commit (`waynchi/gamedevbench@54589a477d6c1a15255707a861db6b01126797aa`), Godot `4.4.1`, Codex `0.171.0`, model `gpt-6.1-sol`, `reasoning_effort = xhigh`, 600s solver timeout, concurrency `3`, and identical Codex TOML settings (`web_search = disabled`, `multi_agent = false`, `multi_agent_v2 = false`, `enable_request_compression = false`, `supports_websockets = false`).

## Codex config (`~/.codex/config.toml`)

```toml
model_provider = "modelrouter"
web_search = "disabled"

[features]
multi_agent = false
multi_agent_v2 = false
enable_request_compression = false

[model_providers.modelrouter]
name = "ModelRouter"
base_url = "http://127.0.0.1:3128/v1"
wire_api = "responses"
supports_websockets = false
```

## Wrapper & CLI Command

`original_case_alias.py` (included alongside this file) wraps `GodotBenchmarkRunner._validate_in_directory` with the same temporary Linux case-sensitivity symlinks (`task_0051`: `Main.tscn -> main.tscn`; `task_0052`: `player.tscn -> Player.tscn`) used by Harbor's verifier:

```bash
/opt/gamedevbench/.venv/bin/python original.py \
  --agent codex \
  --model gpt-6.1-sol \
  --solver-timeout 600 \
  --parallel 3 \
  --effort xhigh \
  --confinement strict \
  --debug \
  --run-name orig-parity-run1 \
  run --task-list tasks.parity30.yaml
```

## Symmetric, Outcome-Independent Transport-Retry Rule

Matching Harbor's `retry.include_exceptions = [NonZeroAgentExitCodeError]` (`max_retries = 2`), Original automatically re-ran any trial where `solver_success is False` and `solver_message` indicated a non-timeout `exit code 1` Codex transport failure (up to 2 retries, regardless of pass/fail verdict). Clean zero-score trials and 600s timeouts were never retried. Both raw Attempt-1 outcomes (`final_results.attempt1.json`) and merged outcomes (`final_results.merged.json`, `orig_retry_log.json`) are archived.
