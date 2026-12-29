# Ten-project Vision2Web comparison

Ten of 193 projects (5.18%) were evaluated three times per side, for 60 independent generations. We retained all 30 observations from the five-site pilot. The five additional projects ran in a second batch using the same agent and judge settings. Each combined round pools the underlying items from the two corresponding rounds. The five additions were selected by public build time within each level of the earlier pool. Public build times come from a different model. The sample may favor shorter projects.

[Selection and protocol](paired-runs.md#sample) · [Five-site pilot](haiku-pilot.md) · [Run arrays](../parity_experiment.json)

## Overall

| Harness | Round 1 | Round 2 | Round 3 | Mean ± sample SEM | Observed range |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 0.549483 | 0.727959 | 0.645102 | 0.640848 ± 0.051565 | 0.549483 to 0.727959 |
| Harbor | 0.456469 | 0.503726 | 0.666355 | 0.542184 ± 0.063567 | 0.456469 to 0.666355 |

The observed ranges **overlap**. The mean difference (Harbor minus original) is **-0.098664**. The mean squared error (MSE) across 10 project means is **0.028052595**. Range overlap by itself does not establish statistical equivalence. Each level had at least one pair that reached grading on both sides without an early agent stop.

Both submissions reached grading in 26 of 30 pairs. Those pairs contributed -0.002551 to the mean Overall difference. Pairs with a deployment failure contributed -0.096114. These are additive effects on the published score, with every deployment zero retained.

Scenario is the only L3 project and carries one third of Overall. Across all three rounds it contributed **-0.133149** to the mean gap (Harbor minus original). The other nine projects together contributed **+0.034485**.

### Deployment failures

| Project | Round | Failed side | Cause | Original | Harbor | Effect on mean gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Foerster Group | 1 | Original | `sudo` required a password | 0.0000 | 0.7910 | +0.016765 |
| Forum Vectorworks | 1 | Original | Missing `start.sh` | 0.0000 | 0.4631 | +0.012119 |
| Scenario | 1 | Harbor | `sudo` required a password | 0.4936 | 0.0000 | -0.054847 |
| Scenario | 2 | Harbor | Missing `start.sh` | 0.6314 | 0.0000 | -0.070151 |

The last column gives each pair's contribution to the three-round mean difference. It uses the original design and case counts within each level. It does not estimate how a failed site would have scored if it had started.

Both comparison harnesses started websites as UID 1000. In separate deployment checks, the two submissions that required `sudo` failed under both launchers and served HTTP 200 under the upstream root configuration. Those checks made no judge calls. The two submissions missing `start.sh` had no entry point. We kept all four zeros. The comparison cannot establish how other full-stack projects would perform or how scoring would change under the upstream root configuration.

## Execution checks

The two launches fell on different UTC dates in 2 of 30 pairs. The [offline replay](paired-runs.md#first-request-alignment) verifies each initial coding request against its recorded day. It also reproduces the automatic retry after an interrupted stream in the first original MakeShift run that reached grading.

An audit of 10,431 recorded tool inputs from 60 coding sessions found no flagged workflow or reference-site lookups. Public network access remained enabled. The traces cannot rule out unlogged activity.

The first native MakeShift build stopped at the gateway while it counted image tokens. We preserved the interruption and applied a single transport rule on both sides. For one specific JPEG, the relay sends a PNG with identical decoded RGB pixels. The rule affected 405 requests across 5 admitted sessions. The source files and judge traffic were unchanged.

Across admitted builds, 390 failed API requests were followed by another successful coding response in the same session. These include 90 signature errors in the first Harbor USGS run, accounting for 15.6 minutes of request time. Each session still counts as one generation.

On the original side, BackupAssist took 79.3, 93.4, 5.7 minutes across the three rounds. Its scores were 0.7765, 0.8744, 0.3033. The third run ended normally after 19 turns. All three designs received visual scores in each run. The short run counts in full.

## Scores by level

The original score is shown first in each comparison. The last column counts project-round pairs that reached grading on both sides.

| Level | Projects | Visual | Functional | Level score | Both graded |
| --- | ---: | ---: | ---: | ---: | ---: |
| L1 · Static | 5 | 0.8099 vs 0.8440 | N/A | 0.8099 vs 0.8440 | 15/15 |
| L2 · Interactive | 4 | 0.4741 vs 0.5296 | 0.6562 vs 0.7396 | 0.5652 vs 0.6346 | 10/12 |
| L3 · Full-stack | 1 | 0.4143 vs 0.1293 | 0.6806 vs 0.1667 | 0.5474 vs 0.1480 | 1/3 |

Upstream pools all design scores within each level. L1 uses that visual mean. L2 and L3 give equal weight to the visual mean and the mean of the functional cases. Overall is the arithmetic mean of the three level scores. Each side has 47 designs and 56 functional cases per round. These are fixed denominators, including zeros from failed deployments.

## Scores by project

In round one the Caplugs GUI judges passed 0/8 cases on the original and 4/8 on Harbor. Both reported a blank page after Back. The original judge marked the next five checks blocked. The Harbor judge reopened the homepage and passed the next check. An offline replay of the first two clicks on both exports reproduced the blank page and showed that the materials page was reachable after reopening home. This helps explain one difference. It does not attribute the entire gap to the judge.

| Project | Original R1 · R2 · R3 | Mean | Harbor R1 · R2 · R3 | Mean | Δ |
| --- | ---: | ---: | ---: | ---: | ---: |
| webpage/classic-clashes | 0.9061 · 0.8160 · 0.8102 | 0.8441 | 0.7063 · 0.8771 · 0.8929 | 0.8254 | -0.0187 |
| webpage/vouchercodes | 0.8123 · 0.8940 · 0.8289 | 0.8451 | 0.8160 · 0.9524 · 0.8313 | 0.8666 | +0.0215 |
| webpage/makeshift | 0.8601 · 0.8601 · 0.7708 | 0.8304 | 0.8661 · 0.8591 · 1.0000 | 0.9084 | +0.0780 |
| webpage/usgs | 0.8403 · 0.9142 · 0.8819 | 0.8788 | 0.8690 · 0.8770 · 0.7604 | 0.8355 | -0.0433 |
| webpage/backupassist | 0.7765 · 0.8744 · 0.3033 | 0.6514 | 0.7183 · 0.7975 · 0.8359 | 0.7839 | +0.1325 |
| frontend/foerstergroup | 0.0000† · 0.7481 · 0.8332 | 0.5271 | 0.7910 · 0.7522 · 0.7980 | 0.7804 | +0.2533 |
| frontend/forum_vectorworks | 0.0000† · 0.5695 · 0.4613 | 0.3436 | 0.4631 · 0.4410 · 0.5178 | 0.4739 | +0.1303 |
| frontend/blackbeltacandelectric | 0.8516 · 0.8453 · 0.8572 | 0.8514 | 0.6777 · 0.7657 · 0.8408 | 0.7614 | -0.0900 |
| frontend/caplugs | 0.1615 · 0.5245 · 0.6083 | 0.4314 | 0.3921 · 0.5507 · 0.5717 | 0.5048 | +0.0734 |
| website/scenario | 0.4936 · 0.6314 · 0.5173 | 0.5474 | 0.0000† · 0.0000† · 0.4440 | 0.1480 | -0.3994 |

† A deployment failure contributes a zero. Project scores precede level pooling. Overall weights each level equally.

## Time and usage

| Harness | Trials | Median min | Range in min | Builder USD | GUI USD | Visual USD | Total USD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 30 | 48.7 | 5.7 to 180.2 | 27.798 | 4.928 | 7.011 | 39.737 |
| Harbor | 30 | 52.6 | 18.2 to 138.5 | 36.026 | 2.405 | 6.746 | 45.176 |

Estimated API charges for this comparison were USD 99.63. This includes USD 84.914 for the 60 admitted trials, including grading recoveries, and USD 14.720 for 16 interrupted attempts. Model selection, earlier DeepSeek attempts and separate reference checks are excluded. Figures use recorded usage and available prices. Role and trial estimates are rounded separately. A request without a usage response cannot be priced. Times include generation and evaluation and are per trial. Concurrent trials overlap in wall time.

## Additional Harbor oracle checks

[Offline verification readout](oracle-checks.png) · [Paired controls](paired-runs.md#reference-checks) · [Reference sources](paired-runs.md#obtaining-reference-implementations)

The oracle agent deployed five fixed public submissions, one for each pilot project. For a negative control we served the same blank page on a separate project at each level. Each row is a single Harbor trial with the regular judges. None of these eight trials enters the 60 coding scores.

| Submission | Project | Visual | GUI pass | Reward |
| --- | --- | ---: | ---: | ---: |
| Reference | webpage/classic-clashes | 0.871693 | — | 0.871693 |
| Reference | webpage/vouchercodes | 0.967857 | — | 0.967857 |
| Reference | frontend/blackbeltacandelectric | 0.849537 | 12/12 | 0.924769 |
| Reference | frontend/foerstergroup | 0.679464 | 5/5 | 0.839732 |
| Reference | website/scenario | 0.472917 | 17/24 | 0.590625 |
| Blank page | webpage/recipecloud | 0.000000 | — | 0.000000 |
| Blank page | frontend/anomali | 0.000000 | 0/5 | 0.000000 |
| Blank page | website/filmmovement | 0.000000 | 0/20 | 0.000000 |

The five public submissions passed 34/41 functional cases in total. All three blank pages scored zero.

The extra judge calls cost an estimated USD 3.340. A startup check only confirms that a site opens. The reference scores measure quality, and the blank page tests how much credit an empty submission can receive. None of these checks certifies perfect solutions for all 193 projects.

## Interpreting the results

The coding and GUI roles used Claude Haiku 5.5 and the visual role used Gemini 3.1 Pro Preview. The gateway returned aliases. The [runtime record](paired-runs.md#live-coding-settings) describes matching inputs, resource limits and observed differences. The [deployment checks](paired-runs.md#deployment-diagnostic) are unscored. The [fixed-site checks](paired-runs.md#reference-checks) measure judge variation separately.
