# DevRev Enterprise-Bench v1 reference solutions

## Overview

This adapter adds executable reference solutions to all 14 native Harbor tasks in DevRev's original L1–L2 release. It verifies each published task digest, copies its files byte for byte, and adds a solution directory. The later 42-task Enterprise-Bench 2.0 release uses different data and interfaces. [Original Harbor Hub dataset](https://hub.harborframework.com/datasets/Enterprise-Bench/l1-l2-bench)

## What is Enterprise-Bench?

DevRev evaluates enterprise agents on a synthetic payments company's engineering, sales, and support workflows. The solutions query CRM, product-management, and file-service tools for accounts, tickets, issues, opportunities, contract schedules and call transcripts. [Upstream repository at the v1 revision](https://github.com/devrev/enterprise-bench/tree/6220f818b0cf678471168d2c626a12fcce24ccf6)

## Adapter Features

| Task | Reference solution |
|---|---|
| `eng-l1-a`, `eng-l1-c` | Join unresolved customer cases to engineering issues on the shared product component. |
| `eng-l1-b` | Counts all historical tickets and open or in-progress tickets per account, including accounts with zero open tickets. |
| `eng-l2-a`, `eng-l2-b` | Compute deduplicated ARR by product area and rank customer-facing issues by revenue impact. |
| `sales-l1-a` | Resolves Marcus Webb and his active opportunities, then ranks their accounts by unresolved ticket count. |
| `sales-l2-a`, `sales-l2-b`, `sales-l2-c` | Reconcile open pipeline, customer decisions and unresolved commitments against the source call transcripts. |
| `sales-l2-d` | Traverse the reporting hierarchy and identify sales activity, deal changes and call evidence within the specified week. |
| `support-l1-a` | Searches the subjects of unresolved tickets for “refund” and ranks the matching accounts, with ticket IDs and subjects. |
| `support-l1-b`, `support-l1-c` | Trace critical engineering issues to active opportunity ACV and identify the natural gap in median ticket age. |
| `support-l2-a` | Read the P1 first-response thresholds from tier-specific MSAs and calculate calendar-hour exposure at the requested cutoff. |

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
