# DevRev Enterprise-Bench v1 reference solutions

## Overview

This adapter adds executable reference solutions to all 14 native Harbor tasks in DevRev's original L1–L2 release. It verifies each published task digest, copies its files byte for byte, and adds a solution directory. The later 42-task Enterprise-Bench 2.0 release uses different data and interfaces. [Original Harbor Hub dataset](https://hub.harborframework.com/datasets/Enterprise-Bench/l1-l2-bench)

## What is Enterprise-Bench?

DevRev evaluates enterprise agents on a synthetic payments company's engineering, sales, and support workflows. The solutions query CRM, product-management, and file-service tools for accounts, tickets, issues, opportunities, contract schedules and call transcripts. [Upstream repository at the v1 revision](https://github.com/devrev/enterprise-bench/tree/6220f818b0cf678471168d2c626a12fcce24ccf6)

## Adapter Features

### Task index

The 14 tasks cover engineering (5), sales (5) and support (4). Task IDs link to DevRev’s original prompts. The services column lists the business systems the reference solution queries. CRM holds accounts, tickets and opportunities, PM holds engineering issues and product components, and Files provides call transcripts and contract schedules.

| Task | What the reference solution does | Services |
|---|---|---|
| [`eng-l1-a`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/eng-l1-a/instruction.md) | Match each open P1 support ticket to its product component and any open engineering issues on that component. Report the customer and its annual recurring revenue (ARR). | CRM, PM |
| [`eng-l1-b`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/eng-l1-b/instruction.md) | Count all tickets and open or in-progress tickets for each account. Rank by the open count and include accounts with zero open tickets. | CRM |
| [`eng-l1-c`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/eng-l1-c/instruction.md) | Match open high-priority or critical issues to accounts on the same product area. Rank accounts within each area by open ticket count. | CRM, PM |
| [`eng-l2-a`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/eng-l2-a/instruction.md) | Rank product areas by ARR exposed to open P0 or P1 tickets. Count each affected account once per area and report the ticket count separately. | CRM, PM |
| [`eng-l2-b`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/eng-l2-b/instruction.md) | Rank open engineering issues by ARR exposed. Identify paying accounts with open tickets on the same component and sum their ARR once per issue. | CRM, PM |
| [`sales-l1-a`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l1-a/instruction.md) | Identify accounts tied to Marcus Webb’s active opportunities and rank them by unresolved ticket count. Report account ownership separately. [Ownership caveat](#notes--caveats) | CRM |
| [`sales-l2-a`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l2-a/instruction.md) | Assess the health of Marcus Webb’s active sales pipeline using opportunity values, stages and customer calls to identify risks and opportunities. | CRM, Files |
| [`sales-l2-b`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l2-b/instruction.md) | Find what is blocking the Vantara expansion deal and what the customer requires for it to move forward. Reconcile the opportunity with the call transcripts. | CRM, Files |
| [`sales-l2-c`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l2-c/instruction.md) | Identify unresolved commitments Marcus Webb made to customers and group the outstanding actions by source call. | CRM, Files |
| [`sales-l2-d`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l2-d/instruction.md) | Trace Sandra Park’s reporting hierarchy and summarize the team’s February 9–14, 2026 activity, deal changes and requests for help using CRM events and dated calls. | CRM, Files |
| [`support-l1-a`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/support-l1-a/instruction.md) | Find open or in-progress tickets with “refund” in the subject. Rank accounts by matching ticket count and list the supporting tickets. | CRM |
| [`support-l1-b`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/support-l1-b/instruction.md) | Link active P0-equivalent issues and unresolved tickets through their product component. Identify exposed opportunities and total their value once per opportunity. | CRM, PM |
| [`support-l1-c`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/support-l1-c/instruction.md) | Rank accounts with at least two unresolved tickets by median ticket age. Use the largest gap between adjacent medians to identify the oldest group. | CRM |
| [`support-l2-a`](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/support-l2-a/instruction.md) | Read the tier-specific P1 first-response thresholds from contract schedules and compare them with open ticket ages at the April 13, 2026 cutoff. | CRM, Files |

All 14 published tasks lacked a `solution/solve.sh` entry point. The adapter adds one to each task. The [per-task verification table](ORACLE_VALIDATION.md) records source-file checks, trial names, Harbor rewards and original judge scores.

Each solution queries the released business interfaces and submits one answer to the task's HTTP endpoint. Solutions run independently of the verifier. The upstream verifier requires a judge credential.

## Generated Task Structure

Each task retains the original `task.toml`, `instruction.md`, `README.md`, Dockerfile, and complete `tests/` directory. Each solution includes a shell launcher, its Python entry point and the modules that produce the answer.

## Run Evaluation / Harness

The original 14 tasks are published under `Enterprise-Bench/l1-l2-bench`. The new reference solutions run from a generated local path. Prepare the v1 conversational base image and start the v1 services using the pinned upstream checkout. With Docker running and the original verifier credential configured, run from the adapter checkout directory:

```sh
harbor run -c run_enterprisebench.yaml
```

The v1 MCP services listen on host ports 8011–8013. The task's submission endpoint is `http://localhost:8000/submit_agent_response`. Docker Desktop supplies the host alias. For native Linux Docker and WSL, run `harbor run -c run_enterprisebench.yaml --extra-docker-compose "$PWD/docker-host-gateway.yaml"` from this adapter directory. The override routes `host.docker.internal` to the Docker gateway. Follow the upstream build and service instructions for the shared infrastructure. [DevRev v1 runbook](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/SKILL.md)

## Usage: Create Task Directories

Run these commands from `src/enterprisebench`. Keep the capitalization of the published package name.

```sh
harbor download Enterprise-Bench/l1-l2-bench --export -o registry
uv run enterprisebench --source-dir registry/l1-l2-bench --output-dir datasets/enterprisebench
```

Use `--task-ids eng-l1-b` to select specific tasks, `--limit N` to limit the selection, and `--overwrite` to refresh existing output. The generated dataset uses the original infrastructure archives from the export. Standalone task folders do not embed those shared services.

## Comparison with Original Benchmark (Parity)

All 14 reference solutions earned a reward of 1.0 in a single Harbor 0.27.0 Docker run on the v1 release. The upstream GPT-5 verifier graded every submission. The job completed with zero exceptions and a mean reward of 1.000. [Terminal screenshot with per-task rewards](oracle-v1.png)

Model-agent parity runs are pending. `parity_experiment.json` is empty.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---:|---|---|---|
| Pending | Pending | Upstream judge pass rate | 0 | 14 adapted tasks | — | — |

The loopback smoke test runs the released CRM and submission applications locally. Each of the three reference solutions submitted exactly once. An independent calculation over the original CRM tables matched every submitted row in order: 42 accounts for `eng-l1-b`, five for `sales-l1-a`, and two for `support-l1-a`. The MCP 1.21.2 test server logged a stream-close exception at disconnect after it returned the query results. Both services shut down and all three checks exited successfully. To reproduce:

```sh
for id in eng-l1-b sales-l1-a support-l1-a; do
  uv run --no-project --python 3.12 --with mcp==1.21.2 --with fastmcp==2.13.1 --with fastapi==0.114.1 --with uvicorn==0.55.0 python tests/smoke_crm.py --bundle registry/l1-l2-bench --tasks datasets/enterprisebench --task-id "$id" || exit 1
done
```

The Docker smoke test exercises the 14 generated solutions against the running upstream services and verifies that each submits one nonempty answer. On Linux, run `bash tests/smoke_v1.sh datasets/enterprisebench` before starting the scored oracle run.

## Notes & Caveats

The upstream sales rubric and reference trajectory identify the owner of TechFlow Payments Inc (`ACC-001`) as `USER-001`. The published v1 CRM fixture assigns the account to `USER-032`, Marcus Webb. An answer faithful to the fixture may lose judge credit on this criterion. The adapter preserves the upstream rubric and derives its answer from the CRM response. [Upstream criterion](https://github.com/devrev/enterprise-bench/blob/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks/sales-l1-a/tests/criteria.yaml)

## Installation / Prerequisites

Use Python 3.12, uv, and Harbor. Source package resolution was checked with Harbor 0.27.0. The generator uses only the Python standard library. Docker and the original DevRev service stack are needed for a Harbor trial. The smoke test needs only Python dependencies and localhost connectivity.

## Troubleshooting

A digest mismatch indicates the selected task is different from the published v1 Hub package. Download the exact package shown above into a fresh source directory. For CRM connection errors in a trial, check that the v1 CRM service is accessible from the task container.

## Citation

```bibtex
@misc{enterprise-bench-2026,
  title = {Enterprise-Bench: An Open Benchmark for Enterprise AI Agents},
  author = {Smith, Jeff and {DevRev Office of the CTO}},
  year = {2026},
  url = {https://hub.harborframework.com/datasets/Enterprise-Bench/l1-l2-bench}
}
```

## Authors & Contributions

DevRev authored the benchmark, released data, and judge. Yifan Xu contributed the reference-solution adapter and fixture-based checks.
