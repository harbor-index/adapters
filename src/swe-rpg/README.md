# SWE-RPG → Harbor Adapter

## Overview

SWE-RPG is a repository-level issue-resolution benchmark. An agent gets a real repository at the commit before a fix and the issue that asked for it, and must change the code so that the project's own tests pass.

- **Task type**: issue resolution in real Java and Python repositories
- **Adapted size**: 163 tasks, the whole benchmark (85 Java, 78 Python, 31 repositories)
- **Provenance**: [paper](https://arxiv.org/abs/2608.09072) | [code and data](https://github.com/Xin-Zhou-smu/SWE-RPG-Bench)
- **Pins**: benchmark at commit `688ed7918cbcabe6c9d9b9f393fad1053b286dd9`; `data/benchmark.jsonl` with SHA256 `90c3f55fe74a111daad93d017d38a834136411678f0f9b03e0193cd076ef35a2`; every task image by its OCI digest. All are recorded in every generated task
- **License**: the pinned upstream repository has no license file. This adapter downloads the authors’ data by SHA-256 at generation time. The public contribution includes no benchmark JSONL, task prompts, developer patches, hidden test patches or per-task parsers. The standalone task directories are generated locally pending clarification of redistribution rights.
- **Modifications**: the rebuild commands, test commands, log parsers and pass rule are unchanged. Notes & Caveats lists every adaptation

## What is SWE-RPG?

SWE-RPG (Zhou et al., 2026) is built from 163 merged pull requests in 31 open-source repositories: 113 bug fixes and 50 feature additions. Each instance records the linked issue, the developers' patch, the tests that the patch makes pass, and a pinned Docker image with the repository and its dependencies.

The primary metric is the resolved rate, following the SWE-bench execution protocol. An instance is resolved when the submitted patch applies, the fail-to-pass tests pass and no pass-to-pass test regresses. The paper evaluates Claude Code, Codex and OpenCode with six models. The average resolved rate is 31.5%, and the best pairing, OpenCode with Kimi K3, reaches 49.7%.

The benchmark also ships reference answers for requirement clarification and implementation planning, which the paper uses with an LLM judge to attribute failures to a stage. Those are diagnostic annotations, not part of the executable score, and this adapter does not use them.

## Adapter Features

The [paired runner](parity/PROTOCOL.md) uses a local driver for the original side. Harbor runs its built-in Claude Code agent with a transport wrapper. Both agents receive identical issue text, with Claude Code installed in the original image build or during Harbor setup.

- One Harbor task per instance, named by the lower-cased instance id: `pypa__pip-13124`
- Uses each instance's pinned task image, its own rebuild, test and print commands, its own log parser, and the pass rule of the benchmark's evaluator
- Grades in a separate verifier container that starts from the same pinned image. The hidden tests, the reference patch and the grader never enter the agent's container
- Records the agent's work as one patch after the agent stops, with a collect hook, and hands only that patch to the verifier
- Removes remotes and post-base history from both images before applying any submission
- Resets paths touched by the hidden test patch to the base commit before applying it
- `--split parity` generates the 16-task parity subset

## Generated Task Structure

```
swe-rpg/
└── <instance-id>/                  # e.g. pypa__pip-13124
    ├── task.toml                   # separate verifier, collect hook, artifact path, pins
    ├── instruction.md              # where the repository is, then the issue title and body
    ├── environment/
    │   └── Dockerfile              # the pinned task image with later git history removed
    ├── solution/
    │   ├── solve.sh                # oracle: applies gold.patch
    │   └── gold.patch              # the developers' patch
    └── tests/
        ├── Dockerfile              # verifier image: the pinned task image, Python if missing, the files below
        ├── test.sh                 # applies the submission and the hidden tests, rebuilds, tests, grades
        ├── grade.py                # log parsing and the pass rule, ported from the original evaluator
        ├── test.patch              # the hidden tests
        ├── rebuild.sh              # the instance's rebuild commands
        ├── run_tests.sh            # the instance's test commands
        ├── print.sh                # the instance's commands that print the test results
        ├── log_parser.py           # the instance's log parser
        └── expected.json           # FAIL_TO_PASS and PASS_TO_PASS test names
```

## Run Evaluation / Harness

### Running with Datasets Registry

These registry commands apply only after publication. Until then, use the local generation and path commands below.

```bash
harbor run -d Xin-Zhou-smu/swe-rpg -a oracle
harbor run -d Xin-Zhou-smu/swe-rpg -a <agent> -m "<model>"
harbor run -d Xin-Zhou-smu/swe-rpg@parity -a <agent> -m "<model>"   # 16-task parity subset
```

### Using Job Configurations

```bash
# From the adapters repository root
harbor run -c src/swe-rpg/run_swe-rpg.yaml

# Or point at a generated dataset directory
harbor run -p datasets/swe-rpg -a oracle
```

For a model run, replace the oracle entry under `agents` in a local copy of the YAML with the desired agent and model. For the offline Claude Code setup, follow the [paired runner guide](parity/README.md).

### Running Individual Trials

```bash
harbor trial start -p datasets/swe-rpg/pypa__pip-13124 -a oracle
```

## Usage: Create Task Directories

```bash
cd src/swe-rpg
uv sync
uv run swe-rpg --output-dir ../../datasets/swe-rpg
uv run swe-rpg --split parity --output-dir ../../datasets/swe-rpg-parity
```

Flags:

- `--output-dir`: destination directory, default `datasets/swe-rpg`
- `--limit`: generate only the first N tasks
- `--overwrite`: replace existing task directories
- `--task-ids`: generate only the listed instance ids (any letter case)
- `--split`: `full` (default, 163 tasks) or `parity` (16 tasks)
- `--data-file`: a local `benchmark.jsonl`; its SHA256 is checked before use

Without `--data-file` the adapter downloads `data/benchmark.jsonl` from the pinned commit into `~/.cache/swe-rpg-adapter` and checks its SHA256.

## Comparison with Original Benchmark (Parity)

### Oracle

Harbor 0.27.0 ran the developer patches on Modal (Linux amd64) with agent networking disabled and the separate verifier. The [manifest](https://github.com/jianghao-zhang/harbor-datasets/blob/b851ee85bec600ad3465e1ffd96467dc7b087686/datasets/swe-rpg/dataset.toml) matches the tasks produced by [the hardened generator](https://github.com/jianghao-zhang/harbor-index-adapters/tree/33e01d1773b7c0fb675bd1c2d0cbcc63c2746aa4/src/swe-rpg). Each retained result has the current task checksum and package digest. Earlier runs on superseded templates do not count.

| Live check | Tasks | Result |
|---|---:|---|
| [Oracle](validation/oracle.csv) | 163 | 163 with reward 1 after one unchanged retry |
| [No-op](validation/nop.csv) | 56 | 56 empty patches, all with reward 0 |

The first attempts on the final packages passed 162/163. In `thealgorithms__java-6793`, the randomized `BubbleSortRecursiveTest.shouldAcceptWhenRandomListIsPassed` raised `StackOverflowError`. All 15 fail-to-pass tests passed and 1 of 8,513 pass-to-pass tests failed. The identical task passed on one retry. The oracle CSV records the successful attempt. The no-op sample covers the 16 parity tasks and 40 other tasks.

The diagnostic `strict_resolved` requires all named tests to pass. It is true for 137/163 oracle tasks. The upstream rule accepts the other 26 despite incomplete reports. See Notes & Caveats for unstable test names and stage exits.

Separate controls on `joke2k__faker-2279` verified the build account, absence of later Git history, protected grader and reward paths, and removal of a stale `reward.json`. A directory occupying a hidden test path and a file blocking its parent each yielded a valid zero.

### Parity

The date in `parity_experiment.json` is the UTC experiment date, December 15, 2026. In [parity.csv](validation/parity.csv), `reward` is the measured binary result and `crosschecked` is the other grader’s binary result on the same test log. A zero means that grader judged the task unresolved. Both columns agree on all 96 trials, including 45 zeros.

The `["None"]` entries for `supported_agents`, `added_agents` and `parity_unmatching_agents` follow the [adapter metadata schema](../../docs/adapters.mdx). The public upstream release has no agent runner. The adapter uses Harbor's installed Claude Code agent with a transport wrapper and introduces no new agent implementation. The compared configuration matched.

The 48 Harbor trials below used the earlier `test.sh` and `grade.py`, before error propagation, history cleanup in the verifier and the non-root build user. The [archived manifest](https://huggingface.co/datasets/jianghao-zhang/swe-rpg-parity-experiments/blob/b122065ea951c38c4a3e898f0ce2a4ad348c347f/adapters/swe-rpg/manifest.json) contains the measured checksums. Replaying all 96 saved test logs through the current grader reproduced every report and pass/fail decision. That checks the scoring rule only.

**Patch replay (Dec 21).** I applied all 96 saved patches to fresh Modal sandboxes built from the final verifier packages and reran the build, tests and parser. All [96 decisions and test reports](validation/patch_replay.csv) matched the archived results after normalizing JSON key order. The first pass exposed a Maven packaging error on OpenAPI Generator 20083 despite passing tests. After the image fix, I repeated its six patches and reran oracle and no-op controls on both changed tasks. The [replay procedure](parity/README.md#recheck-saved-patches-without-inference) checks verifier execution on fixed patches. It does not repeat agent generation or patch collection.

[Harbor Index PR](https://github.com/harbor-index/adapters/pull/108) · [Initial PR #156](https://github.com/harbor-framework/adapters/pull/156) · [Upstream](https://github.com/Xin-Zhou-smu/SWE-RPG-Bench/tree/688ed7918cbcabe6c9d9b9f393fad1053b286dd9) · [Pinned paired runner](https://github.com/jianghao-zhang/harbor-index-adapters/tree/57390a44b2a0597d4947c89a3fee7ccbdf6290e8/src/swe-rpg/parity) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/369) · [HF parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/366) · [Pinned evidence](https://huggingface.co/datasets/jianghao-zhang/swe-rpg-parity-experiments/tree/b122065ea951c38c4a3e898f0ce2a4ad348c347f/adapters/swe-rpg)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---:|---:|
| claude-code@2.1.346 | devin/deepseek-v4-1-flash-1017 | Resolved rate (%) | 3 | 16/163 (9.8%) | 54.17 ± 2.08 | 52.08 ± 2.08 |

| Runner | Run 1 | Run 2 | Run 3 |
|---|---:|---:|---:|
| Original | 8/16 | 9/16 | 9/16 |
| Harbor 0.27.0 | 8/16 | 9/16 | 8/16 |

The ranges overlap from 50.00% to 56.25%. The two runners agreed on 41 of 48 task–round pairs. Agreement was 24/24 for Java and 17/24 for Python. These counts describe eight tasks per language repeated three times. The seven disagreements span five Python tasks, with four wins for the original runner and three for Harbor.

Only `joke2k__faker-2309` differed in the same direction twice. In rounds 2 and 3, the two runners produced different patches. Both passed all 2,206 regression tests in each round. The original runner passed both target tests, while Harbor passed one and failed the other. Both grading implementations returned identical reports on all 96 test logs. The [per-trial results](validation/parity.csv) include test counts and patch hashes.

The gateway recorded DeepSeek-V4.1-Flash-1017 as the served model. I checked the 96 transcript hashes against `validation/parity.csv`. All 4,830 Messages requests and 13,155 assistant events recorded `devin/deepseek-v4-1-flash-1017`. These records identify the model reported through the gateway.

The same [16 tasks](src/swe_rpg/parity_task_ids.txt) were used throughout, eight Java and eight Python sampled from sorted IDs with seed `20261125`. Both sides used Modal (Linux amd64), four CPU cores, an 8 GiB memory request, 3,600 seconds for the agent and 7,200 for grading. Each full round finished on both sides before starting the next.

The benchmark provides only a gold-patch evaluator. Our [original-side driver](parity/run_agent_modal.py) is a custom harness. It imports the pinned upstream parser, reporting function and helpers. Both implementations use our prompt, repository cleanup, submission-first patch order and hidden-file reset. Upstream applies its test patch first and has no agent runner. The comparison therefore cannot independently validate those shared choices. The [reproduction guide](parity/README.md) includes both launch commands and the scoring script. No upstream code fork is distributed. To check the pinned data, evaluators and identical prompts without making model calls, set `UPSTREAM` to the pinned checkout and `PARITY_TASKS` to a fresh directory and run from the adapter directory:

```bash
uv run swe-rpg --split parity --data-file "$UPSTREAM/data/benchmark.jsonl" --output-dir "$PARITY_TASKS"
python parity/settings.py
```

## Notes & Caveats

- **What the agent is told.** The paper defines the input as the repository at the base commit plus "a user requirement in natural language", which it also calls the issue description. The instruction is one sentence that says where the repository is, followed by the title and body of each linked issue. The pull-request title and body are left out because they describe the fix. Issue comments are left out because they can discuss the fix. The paper does not publish its prompt, so this wording is the adapter's
- **Both repositories are pinned to the pre-fix history.** In the published images the repository can still have its upstream remote, and then the fix is reachable with `git log origin/main`. Both images share a build step that removes the remotes, deletes every ref that is not the current branch or a tag on the base commit's history, and prunes unreachable objects. The build checks that `HEAD` is the base commit and no later history is reachable. The Maven plugins in `langchain4j__langchain4j-2192` require a ref named `origin/main`. Both images recreate a local `origin/main` at the base commit after pruning. This adds no remote URL or later history. In the Dec 21 oracle run the build still exited 1 on an unresolved snapshot dependency, and the test command exited 1 on unrelated integration tests. All 5 target and 1,343 regression tests passed. The no-op had no passing target tests.
- **JUnit image cleanup.** The image of `junit-team__junit-framework-4474` keeps the `junit-<random>` result directories of an earlier Gradle test run. On Modal, the first run of each Gradle test task deleted its old directory and then stopped with `Could not read path` on the deleted file, so the hidden tests never ran. In plain Docker the same Gradle task (`:platform-tests:test`) deleted its old directory and ran normally, so the failure is specific to that sandbox. The agent image and the verifier image of this task delete those directories at build time. `IMAGE_FIXUPS` in `adapter.py` holds this step and the reason
- **Leftover files are removed.** Untracked, non-ignored files in the published image, such as a `test-output.log` from an earlier run, are deleted from both the agent image and the verifier image. An agent's own test run can recreate such a file, and it then becomes part of the submitted patch; if the verifier image still held the old copy, that patch would not apply
- **One task keeps its Python environment through a local ignore rule.** `pylint-dev__pylint-9712` has its virtual environment in `venv/` inside the repository, and git does not ignore it there: the repository's `.gitignore` does not list it, and this environment has no `.gitignore` of its own, unlike the environments of the other pylint tasks. The cleanup above would delete it. Both images of this task add `venv/` to `.git/info/exclude` first, so the environment stays and never becomes part of a submitted patch. A full oracle run found this: it was the only task that the cleanup broke
- **Some published images are not clean checkouts.** In several images the working tree already differs from the base commit before any agent runs. In `aws-cloudformation__cfn-lint-3377`, for example, a diff against the base commit after the oracle ran listed 2,086 files, and the reference patch has 2. Such a diff contains changes the agent never made, and it does not apply to a fresh copy of the same image. The agent image records its starting working tree as a commit under `refs/task/start` at build time. That commit's parent is the base commit, and it is not on any branch
- **How the submission reaches the verifier.** A collect hook recreates the patch directory, then runs `git add -A` and `git diff --cached --binary refs/task/start` in the agent's container after the agent stops, so the patch holds only what changed after the task started. The verifier applies that patch to a fresh copy of the image. Collection is best-effort in Harbor. A missing patch, including after a collect timeout, currently scores zero.
- **Order of patches.** The original evaluator applies the test patch and then the gold patch. For an agent's patch the adapter follows the SWE-bench order the paper cites: apply the submission, reset the files that the test patch touches to the base commit, then apply the test patch. A directory or symlink at a test file, or a file or symlink blocking its parent, is a submission conflict and scores zero. An unexpected failure applying the hidden patch after reset is a verifier error.
- **Two upstream test commands exit 2.** The pinned release includes stray setup text in two `test_cmds` fields. In `TheAlgorithms__Java-7065`, a shell syntax error prevents the test stage from running Maven. This task depends on `mvn clean package` in the rebuild stage to run the hidden tests through Surefire. In `pdm-project__pdm-2655`, pytest runs before the shell encounters trailing submission and parser text. The adapter preserves both upstream commands. The print stage reads the test reports produced earlier, and the grader evaluates their test statuses. Both stage exits are recorded in [the oracle results](validation/oracle.csv).
- **Build-user compatibility.** In `openapitools__openapi-generator-20083`, the verifier removes a stale `/tmp/dependency-reduced-pom.xml` at image build time so Maven Shade can write it as the build user. OpenRefine's spreadsheet exports need a writable Apache POI temporary directory. Its verifier assigns `/tmp/poifiles` to the build user. The Pylint verifier clears the image's stale root-owned `/tmp/CONFIG` before the configuration tests create their own file. Keycloak 39361 also needs the pnpm store and its recorded location moved from the image's root account to the build user's home. These changes leave the test definitions unchanged.
- **Verifier permissions.** The verifier prepares patches and scores results as root. Only the project and build user's home are made writable for the repository commands. Rebuild, test and print run as an unprivileged user with no supplementary groups and no privilege gain on exec. The grader, expected results and verifier logs remain root-only. The entry point clears both reward files at startup and removes any stale `reward.json` immediately before grading because Harbor reads it first. Repository code can still influence the test output that its own test process produces.
- **Pass rule.** `grade.py` keeps the evaluator's rule: no fail-to-pass test fails, no pass-to-pass test fails, and at least one fail-to-pass test passes. One passing fail-to-pass test can therefore suffice even if the rest are skipped or unreported. To expose incomplete runs without changing the upstream reward, `summary.json` also reports `strict_resolved`, which requires every expected test in both groups to pass. All 51 resolved parity trials also meet that stricter criterion. The benchmark relies on this: several instances list the same test under more than one spelling. The paper states a stricter rule, that all fail-to-pass tests pass; the adapter follows the code. The data needs the looser rule: in `grpc__grpc-java-12466`, 655 of the 656 fail-to-pass names contain a JVM object hash such as `TestParam@6987b0e8`, which changes on every run, and exactly those 655 names were unreported in the oracle run. Four instances have such names. In both the original and current oracle runs, 26 tasks lacked some expected test names and still counted as resolved.
- **Coverage of incomplete reports.** All 26 oracle tasks that pass only under the upstream rule are Java tasks. Only `spotbugs__spotbugs-3486` appears in the 16-task parity sample. All 96 parity outcomes are unchanged under the strict rule. The [no-op controls](validation/nop.csv) cover 9 of the 26, including `grpc__grpc-java-12466`. All nine empty patches scored zero. For the gRPC no-op, the parser reported one failed fail-to-pass test and 655 missing names. The rebuild and test stages both ran Gradle and failed at `grpc-core:test`. The print step emitted XML but exited 1 because its second glob matched no files. The verifier successfully parsed the output and assigned zero under both rules.
- **Three gRPC tasks run fewer tests on Modal.** In `grpc__grpc-java-11933`, `-12441` and `-12466`, the test `XdsTestServerTest > check_ipv6` cannot bind the IPv6 loopback address in a Modal sandbox. Gradle then stops, and the modules after `grpc-interop-testing` do not run. In `-12441` this left 68 further fail-to-pass names unreported in the oracle run. The pass rule above still accepts these runs
- **Verifier network.** The verifier retains public network access for dependency installation. Patched build files also run with outbound access, so a separate verifier alone does not rule out fetching external code.
- **Network.** Both measured agents ran offline with WebFetch and WebSearch disabled. Both could reach the selected model through a loopback relay. Installation and the separate verifier can download dependencies. Offline agents may not be able to run every test before submission. An earlier public-network pilot accessed a later upstream source file. All ten public-network trials were excluded.
- **Trial accounting.** The five isolated pilot pairs are part of round 1. Four setup failures before inference are excluded. Across the 96 completed trials Claude Code recovered from 85 HTTP 429 responses. The relay blocked one request for a different model in Harbor round 3 on `pylint-dev__pylint-10424` before forwarding. That attempt lacked a final CLI result. Its partial patch and the replacement on the same pinned model both scored zero. Counting the partial result instead does not change the statistics. A connection reset in the outer launcher for Harbor round 3 on `spotbugs__spotbugs-3486` left a complete CLI transcript and valid verifier result. That zero was kept.
- **Costs.** The 96 retained trials used 5,774,311 uncached input tokens, 273,484,928 cache reads and 2,278,547 output tokens. The estimated model cost at $0.15, $0.003 and $0.60 per million tokens respectively is $3.05, excluding compute, pilots and provider retries.
- **Failure handling.** The verifier reports zero for a missing or invalid agent patch. Missing verifier dependencies, broken hidden test setup or parser exceptions yield verifier errors. The success rule on parsed tests is the upstream rule. The tests may return nonzero even on a resolved task because the evaluator checks the designated test groups.
- **Python in the verifier.** The log parsers are Python. Some Java task images have no Python, so the verifier image installs `python3` with the image's package manager when it is missing. The agent image is not changed in this way
- **Platform.** The task images are published for `linux/amd64` only. Both Dockerfiles name that platform
- **Resources and time.** 4 CPUs and 8 GB, the defaults of the original Docker evaluator. The verifier timeout is 7200 seconds, its default run timeout. The paper gives no agent time limit; the adapter uses 3600 seconds
- **Not adapted.** The clarification and planning references under `data/mid-groundtruths/` and the LLM-judge failure attribution

## Installation / Prerequisites

- Docker on a `linux/amd64` host, or a cloud sandbox. Emulation on other hosts works for small tasks and is slow
- Harbor CLI (`uv tool install harbor`). The results in this README were produced with Harbor 0.27.0
- Python 3.11 or later and `uv`:
  ```bash
  cd src/swe-rpg
  uv sync
  ```

## Troubleshooting

- **`no matching manifest for linux/arm64`.** The images are amd64 only. Use an amd64 host or a cloud sandbox
- **The image build fails at the git step.** The build checks that `HEAD` is the instance's base commit and that no later commit is left. A failure means the published image differs from the dataset record
- **A Java task runs out of memory.** Run one trial at a time, as the original evaluator advises

## Citation

```bibtex
@misc{zhou2026swerpg,
  title         = {A Unified Issue Resolution Benchmark for Requirement Clarification, Planning, and Code Generation for Coding Agents},
  author        = {Zhou, Xin and Chong, Chun Yong and Kim, Kisub and Peng, Yun and Shu, Rui and Wu, Zihan and Han, Xu and Yuan, Guowen and Zhuang, Zeyang and Kim, Jounghoon and Ju, Jeongjin and Ju, Seongmin and Yoon, Taein and Lo, David},
  year          = {2026},
  eprint        = {2608.09072},
  archivePrefix = {arXiv}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Jianghao Zhang](https://github.com/jianghao-zhang).

Issues and pull requests are welcome in the adapters repository.
