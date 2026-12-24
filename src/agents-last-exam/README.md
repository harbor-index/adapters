# Agents' Last Exam: Windows KiCad tasks

## Overview

This draft converts two [ALE v1.1](https://github.com/rdi-berkeley/agents-last-exam/tree/2e91edd3cd26baa35a38127c90c8e5241dfbe62f) tasks. Start with PCB layout: it needs only public files. Navswitch also needs approved verifier references. No dataset, reference answers, VM image or model credentials are distributed here.

## What is Agents' Last Exam?

[Agents' Last Exam](https://agents-last-exam.org/) evaluates agents on professional work in real applications. These two tasks use KiCad on a Windows desktop. One asks for a routed circuit board; the other asks for a repaired project and fabrication outputs.

## Adapter Features

- Fetch a fixed set of files from the pinned ALE code and [public data](https://huggingface.co/datasets/agents-last-exam/agents-last-exam-data) revisions. Check SHA-256 before importing any task code.
- Render the instruction using upstream `load()`. For example, the runtime Navswitch prompt includes a library-qualified footprint constraint missing from the shorter task card.
- Run upstream `evaluate()` on the guest through a small file and command session. Use the same evaluator and KiCad DRC logic, not a reimplementation of the score. Preserve fractional rewards.
- Upload only inputs, launcher and preflight to the workdir. Harbor stages verifier files after the agent phase.

## Generated Task Structure

```text
ale-engineering-pcb-layout-kicad-1/
  task.toml                  # Windows workdir, timeout, source revisions, output artifact
  instruction.md
  environment/               # input/, software/, preflight.py
  tests/                     # test.bat, verify.py, case.json, upstream tasks/
  solution/                  # optional, only with --oracle-dir
```

## Run Evaluation / Harness

Generate tasks first (below). Run from the adapters repository root against a **fresh Windows desktop**. Configure the Windows pool and template in `src/agents-last-exam/run_agents-last-exam.yaml` for your account. Selecting an ALE snapshot name does not install KiCad or choose a Cua Cloud pool.

```bash
# Check the generated task locally without starting a VM.
harbor run -p datasets/agents-last-exam -a nop --dry-run -y

# With a configured Windows pool and independently prepared oracle outputs:
harbor run -c src/agents-last-exam/run_agents-last-exam.yaml -y
```

For an empty-output check replace `oracle` with `nop` in the config. For real trials use a Windows-capable agent with desktop tools. The guest writes its scalar score to `C:/logs/verifier/reward.txt`. Harbor collects the submission under `artifacts/output/`.

## Usage: Create Task Directories

From `src/agents-last-exam/`:

```bash
uv sync --locked
uv run agents-last-exam --output-dir ../../datasets/agents-last-exam
```

| ALE task ID | Selection | Verifier inputs |
| --- | --- | --- |
| `engineering/pcb_layout_kicad_1` | Default | Public schematic, KiCad CLI on the guest |
| `engineering/kicad_navswitch_library_integration_release_002` | Added when passing `--reference-dir` | Approved local `gold_project/` and `expected_outputs/` |

Use `--task-ids` with one or more IDs to restrict selection, `--limit N` to take the first N, and `--overwrite` to regenerate matching tasks. For providers that take an image ID use `--image IMAGE_ID`; by default `docker_image` carries the ALE snapshot label `cpu-free`.

```bash
# Optional Navswitch export for authorized operators. Keep this destination private.
uv run agents-last-exam --output-dir /path/to/private-tasks \
  --task-ids engineering/kicad_navswitch_library_integration_release_002 \
  --reference-dir /path/to/kicad_navswitch_library_integration_release_002/base/reference
```

Use the [ALE v1.1 reference revision](https://huggingface.co/datasets/agents-last-exam/agents-last-exam-reference/tree/e6a990308d79da249d596871c2cc9a40396e4e22) only with approval. This option copies locally supplied reference files into **tests/reference/**. Do not publish that export, mount it in the solver, or give an agent access to the host task tree.

To replay independent known-good submissions, pass `--oracle-dir DIR` where each solution lives under `DIR/<ALE task ID>/base/output/`. The generated Oracle copies those files into the same output directory the agent uses. No solution is synthesized or taken from verifier references.

## Comparison with Original Benchmark (Parity)

Not run. Windows oracle verification and matched model runs are pending. There is no registry release or parity result.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Pending | Pending | Mean ALE score | 0 | 2 tasks | Not run | Not run |

To check conversion from this directory:

```bash
uv run python -m unittest discover -s tests -v
ALE_PUBLIC_TESTS=1 uv run python -m unittest discover -s tests -v
```

The second command downloads public files. Its synthetic markers check staging and missing-reference errors, not answers or scores.

## Notes & Caveats

- This slice covers only the two KiCad tasks, not the other 120 selected tasks. It assumes the upstream base variant. Both use the default setup without required credentials.
- The guest uses `C:/ale` instead of ALE's default E: drive. A local guest session supplies just the calls these evaluators need. A Harbor backend must stage the environment directory in the configured workdir and use a fresh desktop per trial.
- The default export is image-only: including a Dockerfile would suppress Harbor's workdir upload. For **non-interactive verifier replay only**, `--container-base IMAGE` instead generates a Windows Dockerfile using your preconfigured KiCad CLI image. A container does not stand in for an interactive desktop evaluation.
- No benchmark or Harbor core modifications are needed. The two exports are experimental; a dry run does not establish that the desktop, CLI or oracle works.

## Installation / Prerequisites

Python 3.11+ and uv for conversion; Harbor 0.27.0 for the local checks. For execution, use a Windows pool with Python 3.11+ on PATH, PowerShell, KiCad 10.0.0 (including `kicad-cli`) and the ALE Windows graphics setup. The sample Cua Cloud config requires that provider's client credentials and a suitable pool.

## Troubleshooting

- Missing input at preflight: check environment-directory upload and the configured workdir.
- Missing verifier file: check the authorized reference root. Missing references are configuration failures, not zero-scoring submissions.
- No solution: use `nop` for a smoke test or supply your own known-good outputs before selecting `oracle`.

## Citation

```bibtex
@article{sun2026agentslastexam,
  title = {Agents' Last Exam},
  author = {Sun, Yiyou and Han, Xinyang and Zhang, Weichen and others},
  journal = {arXiv preprint arXiv:2606.05405},
  year = {2026}
}
```

See the [upstream software and data licenses](https://github.com/rdi-berkeley/agents-last-exam#license) and the separate reference access conditions.

## Authors & Contributions

Benchmark: the Agents' Last Exam authors. Windows KiCad adapter: 智能知识 ([@richer421](https://github.com/richer421)).
