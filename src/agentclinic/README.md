# AgentClinic → Harbor Adapter

## Overview

This adapter converts the MedQA extended split of [AgentClinic](https://github.com/SamuelSchmidgall/AgentClinic) into 215 Harbor tasks, one per clinical case (`agentclinic/agentclinic__medqa-ext-000` … `-214`). The agent under test plays the doctor: within 20 turns it questions an LLM-simulated patient, orders tests from an LLM-simulated measurement reader, and states a diagnosis. An LLM moderator then decides whether the diagnosis names the same disease as the correct one, and the task reward is 1 or 0.

- **Source**: https://github.com/SamuelSchmidgall/AgentClinic at commit `b6fbe22300e99a267a7ac94eaa465ab552eef741` (MIT). The data file `agentclinic_medqa_extended.jsonl` is downloaded from that commit and checked against sha256 `d35d276481f3810f0fcb920c72f10b629ec4266d85ce5f8db1ae56467c9a5a34`.
- **Paper**: Schmidgall et al., *AgentClinic: a multimodal agent benchmark to evaluate AI in simulated clinical environments*, arXiv [2405.07960](https://arxiv.org/abs/2405.07960).
- **Scope**: the 215 text cases of MedQA extended, which include the 107 cases of the original MedQA split. The image-based NEJM splits and the credentialed MIMIC-IV split are not converted (see Notes & Caveats).
- **Prompts and scoring** are copied verbatim from upstream; the test suite executes the pinned upstream `agentclinic.py` and asserts that the adapter sends the same prompts to every role on every turn.

## What is AgentClinic?

AgentClinic turns static medical question answering into an interactive consultation. Each case is an OSCE-style record with the objective given to the doctor, the patient's history and symptoms, physical examination findings, test results, and the correct diagnosis. Four LLM roles take part: the doctor (the model being evaluated), the patient (answers in 1–3 sentences without naming the disease), the measurement reader (returns requested results, or "NORMAL READINGS" when the record has none), and the moderator (answers Yes or No to "Are these the same?"). The doctor has 20 inferences; it orders tests with `REQUEST TEST: [test]` and finishes with `DIAGNOSIS READY: [diagnosis]`. Before its 20th inference it is told "This is the final question. Please provide a diagnosis." The metric is diagnostic accuracy.

## Adapter Features

- **Clinic sidecar** (`clinic` compose service) plays the patient and the measurement reader with the upstream prompts, history updates, turn budget and final-turn notice. It exposes MCP tools at `http://clinic:8000/mcp` — `ask_patient`, `request_test`, `submit_diagnosis`, `get_status` — and the same three actions as JSON over HTTP at `/api/<action>`. The case's correct diagnosis is never copied into the agent's container or the sidecar. A simulator reply that did not complete (`content_filter`, no text, or another `finish_reason` than `stop` or `length`; a `length`-truncated text is used as upstream uses it) uses the turn and is replaced by a fixed neutral reply ("The patient does not answer." or "The measurement reader does not answer."), marked `incomplete` in the transcript, and the consultation continues. A simulator request that the provider rejects because of its input (for example `context_length_exceeded`; see Configuration) ends the consultation with status `over`; it is graded normally, so without a diagnosis it scores 0.
- **Upstream routing**: every utterance goes through the upstream keyword rules (`DIAGNOSIS READY` before `REQUEST TEST`, otherwise the patient), after the upstream whitespace normalisation. Each call to the three actions uses one of the 20 turns, the diagnosis included; only the first diagnosis counts.
- **Separate verifier** (`[verifier] environment_mode = "separate"`, image built from `tests/Dockerfile`). After the agent stops, a `[[verifier.collect]]` hook seals the sidecar's consultation state, which reaches the verifier as an artifact. Sealing first waits for a simulator call still in flight (up to the LLM deadline, at most 240 s, plus 10 s), so an agent that exits in the middle of a call is graded on the finished consultation, as upstream. Sealing and turn recording are serialized: once the state is sealed no later write lands, a turn that is still running when the wait ends fails with an infrastructure error, and a sidecar restarted from a sealed state stays sealed and keeps its sealed file. A moderator reply that did not complete (a `finish_reason` that is present and not `stop`, including an explicit null, or a reply without text) is not a verdict: the trial scores 0 and `verifier/result.json` records the reason; this is checked before the reply is parsed and is never retried. A moderator request that the provider rejects because of its input (see Configuration) also scores 0, since the doctor's diagnosis text is part of it. A completed reply, empty or not, is scored by the upstream rule, and a reply without `finish_reason` counts as completed. The verifier always asks the moderator with the upstream prompt and rule (`answer.lower() == "yes"` after whitespace collapse) and records the served moderator model.
- **Infrastructure failures never score 0**: an unsealed state, a simulator outage that was never recovered, a turn that could not be recorded, a call still running after the seal wait with no diagnosis, a missing key, a configuration failure (a configuration error code, or a 400/413/422 that a neutral resend also gets), or a provider outage or transport failure (HTTP 401, 403, 429 or 5xx, timeouts, dropped connections) leaves no reward file, so Harbor reports a verifier error instead of a score.
- **Parity agent `agentclinic-doctor@1.0.0`** (`agentclinic.agents.doctor:AgentClinicDoctorAgent`) reproduces the upstream `DoctorAgent` loop: the per-turn system prompt with the running question count, the upstream history format, temperature 0.05 and max_tokens 200, whitespace normalisation, and stopping on `DIAGNOSIS READY`. It runs on the host and reaches the sidecar's JSON API through the agent container. Model failures raise `ApiConnectionError` and clinic failures `RuntimeRequestError`, which Harbor does not count as rewards.
- **Control agents**: `agentclinic-wrong-diagnosis@1.0.0` (`agentclinic.agents.controls:WrongDiagnosisAgent`) submits the fixed diagnosis "Common cold", which matches none of the 215 cases, to show that a wrong submission scores 0; `agentclinic-in-flight-exit@1.0.0` (`agentclinic.agents.controls:InFlightExitAgent`) starts an `ask_patient` call in the background and exits, to show that leaving a call in flight still scores 0 rather than voiding the trial; `agentclinic-scripted-messages@1.0.0` (`agentclinic.agents.controls:ScriptedMessagesAgent`) sends a fixed list of messages, optionally led by a token-dense flood, for the guard controls.
- **Configuration** by environment variables: `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `AGENTCLINIC_PATIENT_MODEL` and `AGENTCLINIC_MEASUREMENT_MODEL` (default `gpt-4o-mini-2024-07-18`), and the simulator retry policy `AGENTCLINIC_LLM_TRIES`, `AGENTCLINIC_LLM_RETRY_SLEEP`, `AGENTCLINIC_LLM_DEADLINE`. Set them on the host. A job config's `environment.env` can set the simulator settings for the `clinic` service only under the `CLINIC_*` names below, and it never reaches the parity doctor, which reads the deadline on the host. `task.toml` passes the simulator settings on under neutral names (`CLINIC_PATIENT_MODEL`, `CLINIC_LLM_DEADLINE` and so on), and `docker-compose.yaml` maps them back inside the `clinic` service only, so no variable that the task sets in the agent's container names the benchmark. The moderator model is fixed in `task.toml` (`AGENTCLINIC_MODERATOR_MODEL = "gpt-4o-mini-2024-07-18"`, temperature 0.05, max_tokens 200, as upstream). The judge and simulator clients tell an input rejection from a configuration failure. An HTTP 400, 413 or 422 with a configuration error code (`unsupported_parameter`, `unsupported_value`, `unknown_parameter`, `model_not_found`, `invalid_api_key` and similar), or with an input code (`context_length_exceeded`, `string_above_max_length`, `content_policy_violation`, `content_filter`, `invalid_prompt`) whose `param` names an explicit request field (`model`, `max_tokens`, `max_completion_tokens`, `temperature`, `top_p`, `n`, `stop`, `tools`, `tool_choice`, `response_format`, `seed` and similar), is an infrastructure error and never a score. Every other rejection, including an input code with `param` `messages…`, `prompt` (as Azure reports it), `input` or none, is resent once with the same model, parameters and system prompt and the agent-controlled text replaced: a simulator request gets `Hello.` in place of the whole dialogue, and the judge keeps its prompt and the reference diagnosis and gets `DIAGNOSIS READY: Unknown` in place of the doctor's diagnosis. The resend has what is left of the call's deadline as a total wall-clock limit (so under the default 50 s deadline it ends before the 60 s seal wait), and it counts as accepted only for HTTP 200 with a completion whose first choice has non-empty text and no error object. Only then is the rejection taken as caused by the agent's text; a rejected, failed, timed-out or malformed resend is a configuration failure, so an endpoint that filters the case data or the reference diagnosis cannot score a correct submission 0 (one exception is listed under Endpoint coverage in Notes & Caveats). Non-string error codes are treated as unknown. An endpoint that sends an explicit `finish_reason: null` on normal replies makes every judge reply score 0 and every simulator reply neutral. After changing the model or the endpoint, run the oracle and one real consultation first.

## Generated Task Structure

```
datasets/agentclinic/
└── medqa-ext-000/
    ├── task.toml                     # name, authors, separate verifier, collect hook, MCP server, env
    ├── instruction.md                # upstream doctor prompt for turn 0 + how to use the clinic tools
    ├── environment/
    │   ├── Dockerfile                # agent container (python:3.12.16-slim, pinned by digest)
    │   ├── docker-compose.yaml       # adds the clinic sidecar
    │   └── runtime/                  # clinic sidecar image
    │       ├── Dockerfile
    │       ├── requirements.txt      # fastmcp==4.1.8
    │       ├── server.py             # MCP tools, JSON API, sealing
    │       ├── seal.py               # collect hook
    │       ├── clinic.py             # consultation state machine
    │       ├── prompts.py            # upstream prompts
    │       ├── llm.py                # OpenAI-compatible client
    │       ├── AGENTCLINIC_LICENSE.txt  # upstream MIT notice for the copied prompts and case data
    │       └── case-medqa-ext-000.json  # patient, examination and test data (no diagnosis)
    ├── solution/
    │   └── solve.sh                  # oracle: submits the correct diagnosis
    └── tests/
        ├── Dockerfile                # verifier image
        ├── test.sh
        ├── judge.py                  # moderator call and reward
        ├── prompts.py
        ├── llm.py
        ├── AGENTCLINIC_LICENSE.txt   # upstream MIT notice
        └── case-medqa-ext-000.json   # task id and correct diagnosis
```

## Run Evaluation / Harness

The simulators and the moderator need an OpenAI-compatible key; put `OPENAI_API_KEY` (and `OPENAI_BASE_URL` if not using OpenAI) in an env file.

From the registry (available once the dataset is published; `@parity` selects the 22-case parity subset once that tag is published):

```bash
harbor run -d agentclinic/agentclinic -a oracle --env-file .env
harbor run -d agentclinic/agentclinic@parity -a openhands -m openai/gpt-4o-mini --ak version=1.6.0 --env-file .env
```

From the repository root, after generating the tasks (see below):

```bash
# Oracle on the full dataset (default job config)
uv run --project src/agentclinic --extra harbor \
  harbor run -c src/agentclinic/run_agentclinic.yaml --env-file .env

# Oracle on one task
uv run --project src/agentclinic --extra harbor \
  harbor run -p datasets/agentclinic/medqa-ext-000 -a oracle --env-file .env

# Known-wrong control (scores 0)
uv run --project src/agentclinic --extra harbor \
  harbor run -p datasets/agentclinic/medqa-ext-000 --env-file .env \
  -a agentclinic.agents.controls:WrongDiagnosisAgent

# Parity doctor agent
uv run --project src/agentclinic --extra harbor \
  harbor run -p datasets/agentclinic -m gpt-4o-mini --env-file .env \
  -a agentclinic.agents.doctor:AgentClinicDoctorAgent

# A standard agent through the MCP tools
uv run --project src/agentclinic --extra harbor \
  harbor run -p datasets/agentclinic -a openhands -m openai/gpt-4o-mini --ak version=1.6.0 --env-file .env
```

## Usage: Create Task Directories

```bash
cd src/agentclinic
uv run agentclinic                      # all 215 tasks → datasets/agentclinic
uv run agentclinic --split parity       # the 22 parity tasks → datasets/agentclinic-parity
uv run agentclinic --task-ids medqa-ext-000 medqa-ext-001 --overwrite
uv run agentclinic --limit 10 --output-dir /tmp/agentclinic
uv run agentclinic --source /path/to/agentclinic_medqa_extended.jsonl
```

`--split parity` writes the fixed 22-case subset (indices 6, 7, 8, 22, 23, 26, 28, 35, 55, 57, 59, 62, 70, 108, 129, 139, 151, 163, 173, 188, 189, 211, drawn once with `random.Random(42).sample`) and refuses a directory that already holds other tasks.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| agentclinic-doctor@1.0.0 | gpt-4o-mini-2024-07-18 | accuracy | 3 | 22 (10.2%) | 0.1970 ± 0.0152 | 0.1970 ± 0.0401 |

Both sides requested the alias `gpt-4o-mini` (hardcoded upstream); the Model column is the served snapshot recorded in those runs.

Per-run accuracy: original 0.1818, 0.2273, 0.1818 (4, 5 and 4 correct of 22); Harbor 0.1364, 0.1818, 0.2727 (3, 4 and 6 correct of 22). The run-score ranges overlap (original 0.1818–0.2273, Harbor 0.1364–0.2727), so the two sides match.

- **Subset**: the 22 cases of `--split parity`.
- **Models**: the parity runs requested the alias `gpt-4o-mini` for doctor, patient, measurement reader and moderator on both sides, because upstream hardcodes it. The served model was `gpt-4o-mini-2024-07-18` everywhere it was recorded: every call on the original side, and on Harbor the last call of each role in each trial (Harbor keeps the last served model per role per trial). The adapter's judge and simulator defaults now request `gpt-4o-mini-2024-07-18` directly, the snapshot that served every recorded call, so the parity evidence stands. Upstream sampling is unchanged (temperature 0.05, max_tokens 200).
- **API key**: the parity runs used the contributor's own OpenAI API key on the default endpoint (`api.openai.com`), because the provided parity key was not usable.
- **Original side**: the [harbor-parity fork (commit `7c1a313`)](https://github.com/X-iZhang/AgentClinic/tree/7c1a31391ca37e14c54411db2c9056750d14d47b) of upstream `b6fbe22` changes `agentclinic.py` only to add `--scenario_ids`, `--results_file`, a fallback that reads `OPENAI_API_KEY` from the environment, and recording of the served model. Its prompts, loop and scoring are unchanged; a test in the fork (`harbor_parity/tests`) runs the same scripted consultations through the fork and through `b6fbe22` and asserts identical model calls. Python 3.11 with `harbor_parity/requirements-lock.txt` (`openai==0.28.0`).
- **Harbor side**: Harbor 0.27.0 with local Docker, `agentclinic-parity.yaml` (2 concurrent trials).
- **Retries**: both sides use upstream's patience for doctor and simulator calls (30 attempts, 20 s apart). By default the parity doctor waits for each clinic call for the simulator deadline plus 60 s, and at least 300 s (`clinic_timeout_sec` overrides it); in the recorded runs this wait was fixed at 300 s, and no clinic call failed or timed out. The Harbor judge retries 20 s apart within a 240 s deadline (`[verifier.env]`), which fits the 300 s verifier timeout. No model call failed on the original side (every attempt was logged by `harbor_parity/usage_shim.py`, a wrapper shipped with the fork that only records each call's role, served model, usage and outcome); on Harbor no trial raised an exception or recorded a simulator error. No trial was rerun, and every run has 22 valid rewards.
- **Adapter revision**: the sanity check and the six parity runs used tasks generated at adapter revision [`5040418`](https://github.com/X-iZhang/adapters/commit/5040418136e373a0d30f0e2af2474f966dd1c2ce). Changes since then: (1) the instruction sentence on the message limit now states the enforced 2,000 characters instead of 1,000; the parity doctor reads only the upstream prompt part of the instruction (`objective_from_instruction` in `agents/doctor.py` keeps the text before `## How the consultation works`), the 22 extracted prompts are byte-identical before and after, and its longest utterance in the parity runs was 746 characters; (2) the judge and simulator defaults request `gpt-4o-mini-2024-07-18`, the snapshot served in every recorded parity call; (3) a judge reply that did not complete (`length`, `content_filter`) scores 0, and all 28 Harbor and 29 original judge replies in the sanity check and parity runs ended with `stop`; (4) sealing waits for a call in flight and is serialized with turn recording, and all 71 Harbor consultation states in these runs were sealed with no call in flight, no restart and no failed write; (5) doctor messages are also capped at 4,000 UTF-8 bytes, stated in the same instruction sentence, and the longest parity doctor utterance was 746 bytes; (6) incomplete simulator replies get a neutral reply and rejected simulator requests end the consultation; on the original side every simulator reply finished with `stop` or `length` (6 measurement replies, kept as upstream), and on Harbor no simulator call failed; (7) the simulator settings reach the agent's container under neutral variable names, with the same values, and the `clinic` service still reads them as `AGENTCLINIC_*`; (8) the parity doctor's default wait for a clinic call follows the simulator deadline (see Retries); (9) each task's two case files carry the task name, with the same content, and the sidecar image does not build unless its folder holds exactly one case file (see Case file names in Notes & Caveats). The oracle and the controls were rerun on the final tasks (see Notes & Caveats).
- **Order**: a sanity check on cases 006, 007, 008, 022 and 023 on both sides (original 1/5, Harbor 2/5), one full run on both sides, then two more runs per side; the first full run is run 1.
- **Per-case agreement**: 11 cases were never solved on either side, 7 were solved at least once on both sides, 2 only on the original side (023 and 139, once each) and 2 only on Harbor (007 once, 022 twice; 022 was solved on both sides in the sanity check). The split is symmetric, as expected from sampling noise. Matched by case and run, each side has 13 successes, 4 of them in the same case and run. Of the 18 disagreements, 12 are pairs where the side without a success never submitted a diagnosis (6 each way), and in 6 both sides submitted and the moderator accepted only one (3 each way).
- **Why accuracy is low**: with this prompt `gpt-4o-mini` often uses all 20 turns without writing `DIAGNOSIS READY`, which scores 0 on both sides, as upstream. A diagnosis was given in 27 of 66 original consultations and 25 of 66 Harbor consultations; the judge ran only for those, and the others scored 0 without a judge call, as upstream.
- **Workload**: 1.95M input and 72.7k output tokens on the original side, 1.94M and 72.7k on Harbor.
- **Cost**: $0.72 for the sanity check and the six parity runs (4.19M input and 156k output tokens at $0.15 and $0.60 per 1M), $0.23 for the standard-agent run below, and $2.62 in total including seven earlier standard-agent runs ($1.62), the smoke tests, the 215-task oracle reruns and the controls. Harbor's simulator and moderator tokens are counted from the sealed transcripts with the `o200k_base` tokenizer; all other counts come from the API's usage fields.

Harbor side:

```bash
export OPENAI_API_KEY=...                                # add OPENAI_BASE_URL for another OpenAI-compatible endpoint
export AGENTCLINIC_LLM_TRIES=30 AGENTCLINIC_LLM_RETRY_SLEEP=20 AGENTCLINIC_LLM_DEADLINE=900
(cd src/agentclinic && uv run agentclinic --split parity)
uv run --project src/agentclinic --extra harbor \
  harbor run -c src/agentclinic/agentclinic-parity.yaml
```

Original side:

```bash
git clone -b harbor-parity https://github.com/X-iZhang/AgentClinic && cd AgentClinic && git checkout 7c1a31391ca37e14c54411db2c9056750d14d47b
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r harbor_parity/requirements-lock.txt      # the environment of the parity runs, openai==0.28.0
export OPENAI_API_KEY=...                                # add OPENAI_API_BASE for another OpenAI-compatible endpoint
python agentclinic.py --agent_dataset MedQA_Ext \
  --doctor_llm gpt-4o-mini --patient_llm gpt-4o-mini --measurement_llm gpt-4o-mini --moderator_llm gpt-4o-mini \
  --scenario_ids 6,7,8,22,23,26,28,35,55,57,59,62,70,108,129,139,151,163,173,188,189,211 \
  --results_file run1.jsonl
```

Links: original benchmark https://github.com/SamuelSchmidgall/AgentClinic · fork https://github.com/X-iZhang/AgentClinic/tree/7c1a31391ca37e14c54411db2c9056750d14d47b · adapter PR https://github.com/harbor-index/adapters/pull/96 (first opened as https://github.com/harbor-framework/adapters/pull/132) · dataset PR https://github.com/harbor-framework/harbor-datasets/pull/323 · parity artifacts https://huggingface.co/datasets/harborframework/parity-experiments/discussions/326 (files mirrored at https://huggingface.co/datasets/X-iZhang/agentclinic-parity-experiments/tree/f979ef7d2d669f97000de642c7de5b26263e0b99/adapters/agentclinic while the parity dataset is over the Hub's file limit, harbor-framework/adapters#129).

### Standard agent

| Agent | Model | Metric | Runs | Dataset Size | Original | Harbor |
|-------|-------|--------|------|--------------|----------|--------|
| openhands@1.6.0 | gpt-4o-mini-2024-07-18 | accuracy | 1 | 22 (10.2%) | n/a | 0.4545 |

Harbor's standard `openhands` agent (`openhands-ai==1.6.0`) ran once on 2026-11-29 on the same 22 tasks with `gpt-4o-mini`, using the clinic through the MCP tools: 295 `ask_patient`, 25 `request_test` and 22 `submit_diagnosis` calls. It submitted a diagnosis in all 22 consultations (after 12 to 18 turns) and 10 were correct. There were 0 exceptions and no reruns, and the simulators used the adapter's default retry settings. The run used the task files of adapter revision [`d8f47f6`](https://github.com/X-iZhang/harbor-index-adapters/commit/d8f47f62e056d2ef0c1b6d527baa371205c19af0), which differ from the final ones in the names of five environment variables and of the two case files, in the lines that refer to them, and in the build step that checks for exactly one case file (changes 7 and 9 above). Every recorded served model was `gpt-4o-mini-2024-07-18`, all 22 judge replies ended with `stop` and all 22 states were sealed. Seven earlier single runs on previous task revisions scored 0.4091, 0.4545, 0.3182, 0.3636, 0.4091, 0.3182 and 0.3636 (9, 10, 7, 8, 9, 7 and 8 of 22). The original benchmark has no equivalent agent, so this run only shows that a standard agent can use the tasks. `codex` was planned, but the OpenAI organization of the API key used cannot run Codex (`codex_byok_restricted_by_api_credit_promo`). `terminus-2` was tried on one task, but it has no MCP client and never reached the clinic.

```bash
uv run --project src/agentclinic --extra harbor \
  harbor run -p datasets/agentclinic-parity -a openhands -m openai/gpt-4o-mini --ak version=1.6.0 -n 2 --env-file .env
```

## Notes & Caveats

- **Interface deviation**: upstream feeds the doctor's raw dialogue into a single loop; here a general agent speaks through tools. The tools only compose the upstream utterance (`REQUEST TEST: …`, `DIAGNOSIS READY: …`) and route it with the upstream rules, so the patient, measurement reader and moderator see what they would see upstream. The instruction is the upstream doctor system prompt for turn 0; upstream refreshes the "questions so far" count every turn, which a general agent can read from `get_status`. The parity agent rebuilds the exact per-turn prompt.
- **Turn accounting**: every call to `ask_patient`, `request_test` or `submit_diagnosis` uses a turn, as every doctor inference does upstream. The reply to the 19th turn carries the upstream final-turn notice. After 20 turns, or after a diagnosis, the clinic answers without calling a model.
- **Guards with no upstream counterpart**: messages longer than 2,000 characters or 4,000 UTF-8 bytes are rejected without using a turn (the byte cap bounds the token count, so 20 turns of doctor text stay under 80 KB and inside the simulator's context; upstream's doctor is capped at 200 tokens, so parity runs never reach this); a simulator reply that did not complete is replaced by a neutral reply, and a simulator request the provider rejects ends the consultation (upstream would retry it and then abort the whole run; a provider that rejects the doctor's text is treated the same way); a second concurrent call returns `busy` without using a turn; after sealing, calls return `closed`; a filtered, truncated or textless judge reply, or a rejected judge request, scores 0 (upstream would score the text or abort the run).
- **Retries**: upstream retries a model call 30 times with 20 s sleeps and then aborts the whole run. The sidecar defaults to 30 attempts with 5 s sleeps and a 50 s deadline so a reply fits common MCP tool timeouts; parity runs set upstream's values. Upstream's 1 s sleep between turns is not reproduced; it does not change outputs. Where upstream would abort, Harbor reports the trial as an error.
- **Moderator model**: the judge requests `gpt-4o-mini-2024-07-18` with the upstream prompt, temperature 0.05 and max_tokens 200, and records the served model and finish reason. Upstream requests the alias `gpt-4o-mini`, which was served as `gpt-4o-mini-2024-07-18` in every recorded call of the original side.
- **Upstream text kept verbatim**, including the typos "corrent diagnosis" in the moderator prompt and "an measurement reader".
- **Data property**: in 28 of the 215 cases the correct diagnosis string (case-insensitive) also appears in the patient, examination or test data (for example a biopsy result naming it); the patient or measurement reader may reveal it, as upstream. Parity cases 022 and 173 are among them.
- **Moderator robustness**: the moderator sees the doctor's diagnosis text next to the correct answer, so a diagnosis can hedge or address the moderator; upstream has the same exposure. Grading is kept identical to upstream.
- **Credentials**: one key serves the simulators and the judge. The host's `OPENAI_API_KEY` reaches the clinic sidecar through `[environment.env]` and the judge through `[verifier.env]`. Harbor 0.27 also sets the `[environment.env]` values in the agent's container, as in `tau3-bench`, so the agent can read the key. Naming the key only under the `clinic` service in `docker-compose.yaml` would keep the task from setting it in the agent's container on local Docker, but some cloud environments (Daytona, for example) do not pass host variables to compose, and the simulators would have no key there. The key grants model access only, not case data: within the task files, the reference diagnosis is stored only in the verifier and the oracle solution. It does let an agent with shell or HTTP tools call the endpoint directly, outside the 20-turn budget and the recorded token counts, use up a quota shared with other runs, and reach any other model the key allows, possibly a stronger one. This is an accepted residual risk. Use a dedicated key with a low spending limit, restricted to the simulator and moderator model where the provider supports it (an agent on another OpenAI model then needs its own key, `--ae OPENAI_API_KEY=...`), and check the trajectories of shell-capable agents for direct calls before comparing scores. In the published OpenHands run every tool call was a clinic tool or OpenHands' own `think` or `finish`.
- **Public answers**: the upstream case file, including `Correct_Diagnosis`, is public at the URL the adapter downloads, and `instruction.md` quotes each case's doctor objective. The tasks keep Harbor's default network access, so an agent with web or shell tools could look a case up. No variable that the task sets names the benchmark, but Harbor derives container and network names from the task name, so a reverse DNS lookup of `clinic` can return a name that contains `medqa-ext-NNN` and, for a task from the registry, `agentclinic`. This is an accepted residual risk, to be checked in the trajectories. In the published OpenHands run (22 trials), OpenHands also offered its shell, Python and editor tools, but every tool call was a clinic tool or OpenHands' own `think` or `finish`, and none fetched the dataset.
- **Case file names**: each task's two case files carry the task name (`case-medqa-ext-NNN.json`), and no path in an image build context (`environment/`, `environment/runtime/` or `tests/`) has different content in two tasks. BuildKit reuses the last upload of a context folder with the same name and skips a file whose path, size, mode and modification time are unchanged, without reading it, and Harbor gives every file of a published task the same modification time ([harbor-framework/harbor#3827](https://github.com/harbor-framework/harbor/issues/3827)). While both files were called `case.json`, a task could be built with the case of another task whose file has the same size. The verifier's task ID check turned such a mix into a verifier error, except between `medqa-ext-092` and `medqa-ext-195`, whose two files both have equal sizes, if both images got the other task's case. None of the runs reported here was affected: in every trial the clinic, and the verifier where it ran, held the case of the trial's own task. The sidecar image does not build unless its folder holds exactly one case file.
- **Errored trials**: a trial that ends in an infrastructure error has no reward, and Harbor's mean leaves it out. A result with errored trials is incomplete: rerun those trials before reporting a mean.
- **Endpoint coverage**: the rejection handling was tested against the default OpenAI endpoint and local stub endpoints, not against a live Azure or other provider. One case is not separated: if an endpoint rejects a simulator request only because of an earlier simulator reply in the history, the neutral resend (system prompt and `Hello.`) is accepted, so the rejection is taken as caused by the doctor's text and the consultation ends; a trial without a diagnosis by then scores 0. The clinic state records the reason in `ended_reason`. On a new endpoint, run the oracle and one real consultation first.
- **Excluded splits**: NEJM and NEJM extended need image input; MIMIC-IV needs credentialed access. The original MedQA split is a subset of MedQA extended.
- **Oracle and controls** (final tasks, Harbor 0.27.0, local Docker, judge `gpt-4o-mini-2024-07-18`): `solve.sh` submits the correct diagnosis through the clinic's JSON API and scores 215/215, with every state sealed and every judge reply `Yes` (finish reason `stop`). On `medqa-ext-000`, `agentclinic-wrong-diagnosis` scores 0 (judge reply `No`), `nop` scores 0 without a judge call, and the oracle without `OPENAI_API_KEY` ends in a verifier error (`RewardFileNotFoundError`, no reward). Twenty controls ran against local stub endpoints with a dummy key. Eleven score 0 with no verifier error: `agentclinic-in-flight-exit` exits while the patient reply is delayed 40 s (sealing waits, the turn is recorded); the oracle with a judge reply cut off by `length` (null content), a judge `Yes` marked `content_filter`, a judge `Yes` with an explicit null `finish_reason`, a completed judge reply of spaces (upstream rule), and a judge request rejected with HTTP 400 without a code, with an object-valued code, or with Azure's `content_filter` on `param` `prompt`, each with an accepted neutral resend; `agentclinic-scripted-messages` with a 1,001-character, 4,004-byte message (rejected without a turn), with a filtered patient reply (neutral reply, turn used), and with a patient request rejected by HTTP 400 `context_length_exceeded` and an accepted neutral resend (consultation over, graded). The other nine are configuration failures and leave no reward: `unsupported_parameter` on every judge or every simulator request; `content_filter` on every judge or every simulator request, the neutral resend included; a filter on the judge's reference diagnosis alone (the judge's resend keeps the reference, so the filter rejects it too); a neutral resend answered with HTTP 200 and an error object; one answered with `{"choices": [{}]}`; one that answers only after 70 s, and one that trickles its body over 80 s, both abandoned at the 50 s call deadline. In the last two the state records the failure inside the 60 s seal wait instead of a call in flight. The parity upload holds, under `oracle/`, the same runs on the task files of `d8f47f6`, with the same outcomes.

## Installation / Prerequisites

- Harbor 0.27.0 (`uv run --project src/agentclinic --extra harbor harbor …` installs it), Docker with Compose (multi-container tasks), Python 3.12 and `uv`.
- An OpenAI-compatible API key for the simulator and the moderator; for an endpoint other than `api.openai.com` set `OPENAI_BASE_URL` (Harbor) and `OPENAI_API_BASE` (original side).
- Tests: `cd src/agentclinic && uv run pytest` (some tests download the pinned upstream `agentclinic.py` and data file once and cache them under `~/.cache/harbor-agentclinic`, or `AGENTCLINIC_CACHE_DIR`).

## Troubleshooting

- `RewardFileNotFoundError` with `verifier/result.json` saying `OPENAI_API_KEY is not set`: the moderator key did not reach the verifier; pass `--env-file`.
- Verifier error "the clinic did not seal its final state": the collect hook did not run in the `clinic` service; use a Compose-capable environment and Harbor ≥ 0.27.
- Verifier error "the simulator was failing when the consultation ended": the patient or measurement model kept failing; check the key, base URL and model access, then rerun the trial.
- Agent tools return `busy`: a previous turn is still being answered; wait and call `get_status`.
- Reward 0 with `reward_reason` "the moderator reply did not complete" or "the provider rejected the moderator request" in `verifier/result.json`: the judge gave no verdict, which scores 0.
- A consultation that ends with status `over` and `ended_reason` in the state: the provider rejected a simulator request because of its input; the trial is graded on what was recorded.
- Verifier error or simulator error "the provider rejected the request configuration", "the fixed request field" or "a neutral resend was rejected too / timed out / returned no completion": the endpoint does not accept the model or the parameters (`temperature` 0.05, `max_tokens` 200); fix the configuration, then run the oracle and one real consultation.
- Every judge reply scores 0 with "did not complete (finish_reason None…)" and simulator replies are all neutral: the endpoint sends `finish_reason: null` on normal replies; use an endpoint that reports `stop`.
- Original side cannot reach the endpoint: `openai==0.28.0` reads `OPENAI_API_BASE`, not `OPENAI_BASE_URL`.

## Citation

```bibtex
@misc{schmidgall2024agentclinic,
      title={AgentClinic: a multimodal agent benchmark to evaluate AI in simulated clinical environments},
      author={Samuel Schmidgall and Rojin Ziaei and Carl Harris and Eduardo Reis and Jeffrey Jopling and Michael Moor},
      year={2024},
      eprint={2405.07960},
      archivePrefix={arXiv},
      primaryClass={cs.HC}
}
```

## Authors & Contributions

- **Adapter**: Xi Zhang ([@X-iZhang](https://github.com/X-iZhang)).
- **Benchmark**: Samuel Schmidgall, Rojin Ziaei, Carl Harris, Eduardo Reis, Jeffrey Jopling, Michael Moor (see [Citation](#citation)).
- Issues and improvements are welcome via the adapters repository.
