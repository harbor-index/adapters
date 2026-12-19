# VimGolf-Gym Adapter

## Overview

Converts the VimGolf-Gym challenge corpus into Harbor tasks. Each task hands the agent a
starting text file and the target version of that file; the agent must answer with a single
line of Vim keystrokes that transforms one into the other. Grading replays those keystrokes in
a fresh `vim` session and compares the saved buffer against the target by sha256.

- Adapter name: `vimgolf-gym`
- Dataset / task namespace: `vimgolf-gym/<challenge-id>`
- Tasks generated: **313** (of 612 challenges in the pinned corpus; see
  [Notes & Caveats](#notes--caveats) for the 299 exclusions)
- Metric: `pass_rate` — binary reward per task, matching upstream's `calculate_stats`
- Parity: **not yet run.** `parity_experiment.json` is deliberately absent; see
  [Comparison with Original Benchmark (Parity)](#comparison-with-original-benchmark-parity).

## What is VimGolf-Gym?

[VimGolf-Gym](https://github.com/james4ever0/vimgolf-gym) is a gym-style environment and
benchmark built on the VimGolf challenge archive. A challenge is a pair of text files — an
input and a desired output — and a solution is a keystroke sequence that turns the first into
the second inside Vim. The sport's scoring is the number of keystrokes, the fewer the better;
the benchmark's reported figure is the pass rate over challenges, where a challenge counts as
passed when the replayed keystrokes reproduce the target exactly and the sequence stays within
the keystroke budget.

Pinned sources used by this adapter:

| Source | Revision |
|--------|----------|
| Benchmark repo | [`james4ever0/vimgolf-gym`](https://github.com/james4ever0/vimgolf-gym) @ `5c29ac25e75e7bdeac60cfe629188135a9b0c10f` |
| Challenge corpus | [`James4Ever0/vimgolf_challenges_and_solutions`](https://huggingface.co/datasets/James4Ever0/vimgolf_challenges_and_solutions) @ `5263d1e9df48f0da07c142818dd27363de232823` |
| Corpus archive sha256 | `dfbb51debdf2e21750969b7a71306e30f0ba411a5ee2499f467e5950e93431c2` |

The corpus revision and the archive digest are both asserted in `main.py`, so a generation run
against drifted data fails instead of silently producing different tasks.

## Adapter Features

- **Grading is upstream's grading.** The verifier invokes the editor with the same flags,
  the same vimrc and the same delivery mechanism as the upstream single-shot verifier
  (`vimgolf-verifier.py` at the pinned revision): `vim -Z -n --noplugin -i NONE +0 -u <vimgolf.vimrc>
  -U NONE '+call feedkeys("<keys>", "t")' --nofork input.txt`, followed by a sha256 comparison
  of the saved file against the normalized target. Keystrokes are delivered through `feedkeys`,
  not a scripted key file, because the two are not equivalent in a headless session.
- **Keystroke budget enforced, as upstream does for parity.** A submission is rejected when its
  keystroke count exceeds the character length of the target. This is upstream's
  `--solution-not-longer-than-output` filter, which upstream's own parity command enables
  (`README.md:410` at the pinned revision), and upstream's agent prompt states the same rule to
  the model. It matters here because the target text is part of the task statement, so without
  the budget any task is passable by retyping the target. The denominator differs slightly from
  upstream's — see difference 3 under [Notes & Caveats](#notes--caveats).
- **Keystroke counting is cross-checked against upstream.** The adapter ships its own tokenizer
  (`src/vimgolf_gym/keystrokes.py`) rather than depending on the upstream package inside the
  task image, which would make the benchmark identifiable to the agent. It is verified to agree
  with upstream's `tokenize_keycode_reprs` on all 612 shipped solutions, and its text
  normalization with upstream's `format_` on all 1224 input/target texts.
- **The grader reads its own reference copies, not the agent's.** The agent is given
  `input.txt` and `target.txt` in `/workspace` and may edit them freely; grading ignores those and
  uses separate copies under `tests/`, together with the grader and the grading vimrc. The task
  image copies only `environment/workspace/`, and the harness mounts `tests/` for verification
  only. `tests/test.sh` writes `0` to the reward file before invoking the grader, so a reward
  file left behind by the agent is overwritten rather than read. This is a property of the task
  layout only; it assumes the harness itself is trusted.
- **The replay is isolated from the agent's files.** It runs in a chroot containing the editor,
  its libraries and its runtime, populated from package manifests and checked against the
  checksums recorded there — which is what stops a submission from reading the target in instead
  of producing it. The grader proves the boundary holds before each grading run and refuses to
  grade without it. See [Notes & Caveats](#notes--caveats) for the two exploits this closes, what
  it does not cover, and the privilege it needs.
- **Final-state grading.** The only thing read from the agent is the first non-empty line of
  `/workspace/solution.keys`. Retries, scratch files and abandoned attempts are invisible to the
  verifier; an agent that writes a wrong sequence and then overwrites it with a correct one passes.
- **No custom agent.** Tasks are ordinary terminal tasks, so Harbor's stock agents work unchanged.

## Generated Task Structure

```
vimgolf-gym/<challenge-id>/
├── task.toml                  # name = "vimgolf-gym/<challenge-id>"
├── instruction.md             # starting text, target text, budget, answer format
├── environment/
│   ├── Dockerfile             # python:3.13-slim-bookworm + vim; COPY workspace/ only
│   └── workspace/
│       ├── input.txt          # starting text (agent-visible)
│       └── target.txt         # target text (agent-visible)
├── solution/
│   └── solve.sh               # writes the verified reference keystrokes
└── tests/
    ├── test.sh                # always rewrites /logs/verifier/reward.txt
    ├── grade.py               # replay + sha256 comparison
    ├── keystrokes.py          # tokenizer shared with the adapter
    ├── grading.vimrc          # the benchmark's vimrc, used for the replay
    ├── starting_input.txt     # ground truth, never in the image
    └── expected_output.txt    # ground truth, never in the image
```

`grade.py` also writes `/logs/verifier/grading_report.json` with the keystroke count, the
budget, the replay status and the outcome (`solved`, `wrong_output`, `over_keystroke_limit`,
`empty_submission`, `no_submission`), which makes a failed trial diagnosable without a rerun.

## Run Evaluation / Harness

**Option 1 — registry (primary, available after the dataset is published):**

```bash
harbor run -d vimgolf-gym/vimgolf-gym
harbor run -t vimgolf-gym/<challenge-id> -a oracle
```

**Option 2 — reference config:**

```bash
harbor run -c src/vimgolf-gym/vimgolf-gym.yaml
```

**Option 3 — local path:**

```bash
harbor run -p datasets/vimgolf-gym -a oracle
harbor trial start -p datasets/vimgolf-gym/<challenge-id> -a oracle
```

Oracle verification, run on the full generated dataset:

```bash
harbor run -c src/vimgolf-gym/vimgolf-gym.yaml   # oracle agent is the default
```

Adapter self-tests. They include a wrong-keystroke negative control, so a replay that silently
does nothing cannot look like a pass, and cases for the grading isolation:

```bash
cd src/vimgolf-gym && python3 -m unittest test_grading -v
```

Seven of the 19 need `vim` and the privileges `chroot` requires, and **skip** elsewhere rather
than passing vacuously — on a developer machine the run reports `OK (skipped=7)`, which is not
evidence that the isolation works. Run them the way grading runs, inside a generated task's
image, to exercise them; `evidence/selftests-in-task-image.log` is such a run.

## Usage: Create Task Directories

```bash
cd src/vimgolf-gym
uv sync
uv run vimgolf-gym --output-dir /path/to/harbor-datasets/datasets/vimgolf-gym   # all 313 tasks
uv run vimgolf-gym --output-dir /path/to/output --split parity                  # 27-task parity subset
uv run vimgolf-gym --output-dir /path/to/output --limit 8                       # first 8 tasks
uv run vimgolf-gym --output-dir /path/to/output --task-ids 4d1b1b97c58eaa2a8a0002fc --overwrite
```

The corpus is downloaded from the pinned revision on each run. Pass `--challenges-dir` to point
at an already unpacked copy instead.

To rebuild the task list from scratch — this is what decides which challenges become tasks, and
it must run in the task image because the result depends on the editor build:

```bash
docker run --rm \
  -v "$PWD/src/vimgolf-gym:/adapter:ro" \
  -v "/path/to/challenges:/corpus:ro" \
  -v "$PWD/out:/out" \
  python:3.13-slim-bookworm \
  bash -c "sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update -qq && apt-get install -y -qq --no-install-recommends vim \
    && python3 /adapter/verify_oracle_solutions.py /corpus /out/oracle_solutions.json"

cp out/oracle_solutions.json src/vimgolf-gym/src/vimgolf_gym/oracle_solutions.json
```

The copy is the step that takes effect: task generation reads the list packaged inside
`src/vimgolf_gym/`, not the container's output directory.

## Comparison with Original Benchmark (Parity)

**Parity has not been run.** `parity_experiment.json` is intentionally absent rather than filled
with placeholder numbers, which is the single remaining `scripts/validate_adapter.py` error for
this adapter. Agents, models and run counts still need to be agreed with the Harbor team per
step 4 of the adapter guide, and the API budget comes from them.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| pending | pending | pass_rate | 0 | 27 of 313 (8.6%) planned | not run | not run |

Planned parity subset: `--split parity` emits every 12th task of the verified set sorted by
challenge id — 27 of 313 tasks (8.6%). The stride makes the subset deterministic and spreads it
over the id order; it is not a stratified sample, and nothing here establishes that it is
representative of the full set. Request the `parity` tag at publish time so it is runnable as
`-d vimgolf-gym/vimgolf-gym@parity`.

Reproduction, once agents and models are agreed — the Harbor side is:

```bash
# Harbor side, parity subset
cd src/vimgolf-gym
uv run vimgolf-gym --split parity --output-dir /tmp/vimgolf-parity
harbor run -p /tmp/vimgolf-parity -a <agent> -m <model>
```

```bash
# Original side: upstream's own single-shot runner, then its evaluator with the same
# keystroke-budget filter this adapter enforces.
git clone https://github.com/james4ever0/vimgolf-gym
cd vimgolf-gym && git checkout 5c29ac25e75e7bdeac60cfe629188135a9b0c10f
pip3 install litellm==1.76.2 vimgolf_gym==0.1.1
python3 vimgolf-benchmark.py --output-jsonl out.jsonl --model <model> \
  --dataset-name vimgolf_challenges_and_solutions --dataset-dir "$(realpath <corpus>)" \
  --dataset-format vimgolf_public --runner single_shot
python3 -u vimgolf-evaluate.py --solution-format vimgolf-benchmark --jsonl-file out.jsonl \
  --validator vimgolf-local --solution-not-longer-than-output \
  --result-savepath eval.json
```

Upstream's single-shot runner is an LLM-completion loop, not a Harbor-compatible agent, so
parity will need scenario 2 of the adapter guide: a fork of the upstream repo with a
Harbor-compatible agent added. No fork exists yet.

## Notes & Caveats

**299 of 612 challenges are excluded.** `src/vimgolf_gym/oracle_solutions.json` records every
challenge with the reason it was kept or dropped, so the split is auditable without rerunning
anything. Most exclusions are missing or unusable oracles; the last two are identity exclusions,
dropped because the text being edited would tell the agent where the task comes from.

| Group | Count | Reason |
|-------|-------|--------|
| Kept | 313 | The shipped human solution fits the keystroke budget and reproduces the target on replay |
| Over budget | 218 | The corpus ships only each challenge's *worst* accepted human solution, and for these it exceeds the target's character length — so there is no reference solution that satisfies the budget the benchmark imposes |
| Replay mismatch | 52 | The shipped solution did not reproduce the target when replayed in the task image. The cause was not investigated per challenge; the editor build differs from the one the solution was recorded against |
| Replay timeout | 5 | Replay did not terminate within the 10 s limit |
| Names the benchmark | 23 | The text being edited contains the benchmark's name, which cannot be reworded without changing the task |
| Carries upstream identifiers | 1 | The text being edited is the benchmark's own leaderboard, listing other challenges' identifiers, titles and player scores |

The over-budget group is a limitation of the published corpus, not of these challenges: a
shorter correct solution exists for every one of them (that is the sport), it is simply not
distributed. Building those 218 oracles by hand or with model help is the obvious way to grow
this dataset later, and is the main reason to revisit it.

**The agent sees the target text, and the budget alone does not make the task honest.** Showing
the target is the benchmark's own task statement, not a leak, and the keystroke budget stops the
degenerate answer of *retyping* it. It does not stop *reading* it: a first cut of this adapter
replayed the submission in the agent's own container, where
`:%d<CR>:r /workspace/target.txt<CR>:1d<CR>:wq<CR>` scored a pass in 37 keystrokes on the probe
task, and 37 keystrokes fits the budget of 308 of the 313 tasks. Deleting `target.txt` from the
workspace does not fix that — the agent rewrites the file with a shell command, which costs no
keystrokes, and reads it back in 18, which fits 310. Reading a file is short, and the budget is
fixed by the benchmark, so tightening it is not the fix.

The fix is isolation rather than a stricter rule: the replay runs inside a chroot containing
the editor, its shared libraries, its runtime and locale data, the grading vimrc and a fresh copy
of the starting file, so the sequence has to perform the edit.
`grade.py` verifies the boundary before grading each task; if the check fails, grading reports
`grading_isolation_unavailable` and scores 0 rather than falling back to an unisolated replay.

A chroot alone was not enough, and the first version of this fix was itself bypassed in review.
The root has to contain the editor runtime, because the grading vimrc runs `syntax on` and
`filetype indent on` and the editor stops at a prompt without it — 1915 files, copied wholesale
out of the same image the agent can write to. The agent then does not need to *modify* anything:
adding one file to that directory is enough, and `:r /usr/share/vim/planted.txt` reads it back
from inside the root, which scored a pass at 42 keystrokes while the report still said
`isolation: verified`, because the self-check only asked whether files *outside* the root were
readable. So the runtime and locale files are now copied only from the distribution's own package
manifests (`/var/lib/dpkg/info/*.md5sums`): a file no manifest lists is never copied, and a file
whose contents no longer match its recorded checksum aborts grading. The editor binary and the
shared libraries `ldd` reports are copied as they are, without a manifest check. Before grading,
the self-check builds a probe root the same way and refuses to proceed if it holds a file or
symlink that was not deliberately placed there, if the editor inside it can read a file outside it, or if the
editor fails to read a control file inside it — without that last check, an editor that did
nothing would look isolated. Both exploits, the measurements and the repros are in
`evidence/reward-hack-probe.md`.

**This requires the privileges `chroot` needs** — the task image runs as root and Docker grants
`CAP_SYS_CHROOT` by default, but a harness that drops it will see every task report
`grading_isolation_unavailable`.

**What this isolation does not cover.** The verifier runs inside the task container and executes
programs from its image: `python3` and its libraries, `chroot`, `ldd`, `mknod`, the editor and its
shared libraries, plus the package manifests it checks against. The agent runs as root in that
image before verification, so replacing any of them — or rewriting a runtime file together with
its manifest entry — can still make a submission pass without performing the edit. So can a
process the agent leaves running into verification: the replay root's runtime files are hard
links into the image, and the unexpected-file check looks at files and symlinks only, so a process
still running can change or add things the check does not see. The manifest check closes the two
exploits that were measured; it does not make the verifier trustworthy against an agent willing
to replace the verifier's tools or keep code running alongside it. Closing that needs the verifier and
everything it runs to come from somewhere the agent cannot write. I have not found a way to do
that from inside a task directory, and would welcome a pointer if Harbor offers one.
`verify_oracle_solutions.py` is not exposed to it: it runs at dataset-build time over the pinned
corpus, which no agent has touched.

**Three differences from upstream.** The first two are in the adaptation rather than the grading,
so they are the first places to look if parity scores diverge; the third changes the grading rule
itself.

1. *The prompt drops upstream's `detail` field.* Upstream includes each challenge's title and
   description; this adapter includes neither, because for 13 of the 313 kept challenges they
   name the benchmark and for 5 they link to its site. Dropping the field wholesale is simpler
   than rewording 13 descriptions, but it does remove context upstream's agent receives.
2. *The answer is read from the first non-empty line of a file.* Upstream takes the **last**
   non-empty line of the model's response (`vimgolf-benchmark.py`, `lines[-1]`). A fork must pick
   one convention and apply it to both sides.
3. *The keystroke budget is computed on the normalized target.* Upstream compares the tokenized
   keystroke count against `len(challenge.output.data)`, the raw text; this adapter compares it
   against the normalized target the agent is actually asked to produce. The two lengths differ
   for 65 of 612 challenges (dos2unix plus a trailing newline) — 35 of them retained tasks — and
   normalization is not uniformly stricter: it shortens 46 targets and lengthens 19. For the
   shipped solutions the difference changes the keep/drop decision for exactly one,
   `5ba020f91abf2d000951055c`, at 208 keystrokes against a raw budget of 210 and a normalized
   budget of 200, excluded here and kept upstream; that single case says nothing about how the
   two limits compare for an agent's submission on the other 35.

**Harbor agents get an affordance upstream's agent does not have.** Upstream's runner is a
single LLM completion with no tools, while a Harbor terminal agent can open `vim` in the
container and try a sequence before answering. Both sides are told the same rules and graded the
same way, but this is a genuine asymmetry and the most likely source of a parity gap. If scores
diverge, test it first by comparing against a Harbor run with tool use restricted, rather than
re-examining the adaptation.

**The upstream package is kept out of the task image on purpose.** Installing it would put the
benchmark's name in `pip list` and give the agent a client that can fetch published solutions.
The tokenizer and vimrc the grader needs are shipped in `tests/` instead, and the tokenizer is
cross-checked against upstream's on the whole corpus.

**Apt indexes are fetched over HTTPS in the Dockerfile.** Plain HTTP to `deb.debian.org` is
blocked on some networks; rewriting the sources to HTTPS makes the image build in those
environments and changes nothing elsewhere.

**No upstream bugs were found or fixed.** Nothing was reported to the upstream repository: the
excluded challenges are a property of what the corpus publishes, not defects.

**Known limitations.** The replay has a 10 s limit per submission, so a legitimate but extremely
slow keystroke sequence would be scored 0. Keystroke counts are not reported as a Harbor metric;
only the binary pass is, which matches upstream's reported figure but discards the golf score.

## Installation / Prerequisites

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Harbor CLI: `uv tool install harbor`
- Docker with the `compose` plugin (`docker compose version` must work; Harbor shells out to it)
- Network access to Hugging Face for the corpus download, unless `--challenges-dir` is used
- No API keys: the oracle agent and the verifier make no model calls

## Troubleshooting

**`harbor run` reports `RuntimeError` for every trial and prints Docker's usage text.** The
`docker compose` plugin is missing. Check with `docker compose version`; install the plugin into
`~/.docker/cli-plugins/docker-compose` if it is absent.

**The image build stalls on `apt-get install vim`.** Container egress is being throttled or
proxied. Check the throughput from inside a container before blaming the Dockerfile; the vim
packages are roughly 45 MB.

**A task fails with `over_keystroke_limit`.** The submitted sequence is longer than the target
text. Check `keystroke_count` against `max_keystrokes` in
`/logs/verifier/grading_report.json`.

**Every task fails with `grading_isolation_unavailable`.** The `isolation` field in
`grading_report.json` says which check refused. `chroot or editor missing` or
`chroot unavailable (exit N)` means the harness drops `CAP_SYS_CHROOT` or does not run the image
as root. A message naming a file and a checksum means that file differs from what its package
recorded — the usual cause is `apt-get upgrade` in a derived image, not an attack, but the grader
cannot tell the two apart and refuses either way. `unexpected file(s) in the replay root` means
something was added under `/usr/share/vim` or `/usr/lib/locale`. `the probe editor did not read a
file inside the root` and `could not read the editor's encoding` mean the editor inside the root
is not behaving like an editor, so the boundary check would prove nothing.

**A task fails with `wrong_output` but the keystrokes look right.** Replay it directly:
`python3 -m unittest test_grading -v` exercises the same `replay()` function, and
`grading_report.json` records whether the editor exited cleanly or hit the replay timeout.

**Generation aborts with a digest or keystroke-count mismatch.** The pinned corpus revision has
changed under you, or `oracle_solutions.json` was rebuilt against a different revision.
Regenerate the task list with `verify_oracle_solutions.py` before generating tasks.

## Citation

The benchmark has no accompanying paper. Cite the repository:

```bibtex
@misc{vimgolfgym,
  title        = {VimGolf-Gym: OpenAI gym like, customizable environment and benchmark for Vimgolf},
  author       = {James Brown},
  year         = {2025},
  howpublished = {\url{https://github.com/james4ever0/vimgolf-gym}},
  note         = {Revision 5c29ac25e75e7bdeac60cfe629188135a9b0c10f}
}
```

The challenge corpus originates from the VimGolf archive and the grading vimrc is taken
verbatim from the MIT-licensed [`vimgolf`](https://github.com/dstein64/vimgolf) client. The
upstream repository is released under The Unlicense.

## Authors & Contributions

- Adapter: Ruoke Zhang
- Benchmark: James Brown (`james4ever0`), VimGolf-Gym
- Challenge corpus and grading vimrc: the VimGolf archive and the `vimgolf` client
