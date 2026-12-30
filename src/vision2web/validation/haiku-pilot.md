# Five-site Vision2Web pilot

The [same five projects](paired-runs.md#sample) were run three times on each side with independent generation. The reported mean and sample SEM use one Overall score per side per round. The five-site sample, local Docker environment and model substitutions await maintainer review.

| Round | Original | Harbor | Harbor − original |
|---:|---:|---:|---:|
| 1 | 0.627178 | 0.489927 | -0.137252 |
| 2 | 0.761022 | 0.557897 | -0.203125 |
| 3 | 0.727359 | 0.708490 | -0.018869 |

The observed run ranges overlap. The mean difference is -0.119749 on a 0–1 scale. Project-mean MSE is 0.04652662. A small repeated sample cannot establish leaderboard equivalence or estimate model quality on the other 188 sites.

Using the original denominators, pairs with a deployment failure contributed -0.092489 to the mean gap. Pairs reaching grading on both sides contributed -0.027260. Across all three rounds Scenario alone contributed -0.133149, as it supplies the entire full-stack level.

The [isolated startup checks](paired-runs.md#deployment-diagnostic) identified 2 sites that started under the released root user after failing under the pilot user. Allowing only their unobserved rewards to range from zero to one puts the difference between -0.163866 and -0.008638. This is an arithmetic bound. The root controls received no model grades.

## Project means

Each contribution to the Overall difference uses the project's fraction of designs and GUI cases within its level. The separate columns show the directions of visual and functional effects after weighting. Summing both effect columns over the five projects gives the signed difference in Overall, up to rounding.

| Project | Original | Harbor | Difference | Visual effect | GUI effect |
|---|---:|---:|---:|---:|---:|
| webpage/classic-clashes | 0.844081 | 0.825430 | -0.018651 | -0.003108 | +0.000000 |
| webpage/vouchercodes | 0.845073 | 0.866567 | +0.021495 | +0.003582 | +0.000000 |
| frontend/foerstergroup | 0.527095 | 0.780412 | +0.253317 | +0.014442 | +0.016340 |
| frontend/blackbeltacandelectric | 0.851364 | 0.761392 | -0.089972 | -0.008051 | -0.009804 |
| website/scenario | 0.547439 | 0.147991 | -0.399448 | -0.047501 | -0.085648 |

## Paired judge coverage

Repeated pilot results are diagnostic. Formal parity remains unverified.

Each deployment zero stays in the metrics. Only sites that started reached a judge. The columns count pairs within a level.

| Level | Both graded | Original only | Harbor only | Neither |
|---|---:|---:|---:|---:|
| webpage | 6 | 0 | 0 | 0 |
| frontend | 5 | 0 | 1 | 0 |
| website | 1 | 2 | 0 | 0 |

## Trial disposition

The 30 admissible records include 3 deployment zeros. We kept those scores. There were 2 scoring recoveries on unchanged submissions. The [Scenario scoring recovery](paired-runs.md#round-three-interruption) contributed a single complete grade. Its incomplete initial assessment remains in the cost total. The ledger identifies 7 technical interruptions outside the comparison. The [execution notes](paired-runs.md#infrastructure-exclusions) describe the review and replacement policy.

| Round | Project | Side | Agent minutes | Total minutes | Visual | Passed cases | Reward |
|---:|---|---|---:|---:|---:|---:|---:|
| 1 | webpage/classic-clashes | original | 92.2 | 95.0 | 0.9061 | — | 0.90608 |
| 1 | webpage/classic-clashes | harbor | 21.4 | 23.7 | 0.7063 | — | 0.70635 |
| 1 | webpage/vouchercodes | original | 8.6 | 12.6 | 0.8123 | — | 0.81230 |
| 1 | webpage/vouchercodes | harbor | 18.0 | 22.0 | 0.8160 | — | 0.81597 |
| 1 | frontend/foerstergroup | original | 14.1 | 27.9 | Did not start | — | 0.00000 |
| 1 | frontend/foerstergroup | harbor | 24.9 | 35.9 | 0.5821 | 5/5 | 0.79105 |
| 1 | frontend/blackbeltacandelectric | original | 29.6 | 42.0 | 0.7031 | 12/12 | 0.85156 |
| 1 | frontend/blackbeltacandelectric | harbor | 24.0 | 36.6 | 0.6053 | 9/12 | 0.67766 |
| 1 | website/scenario | original | 48.5 | 91.7 | 0.3622 | 15/24 | 0.49362 |
| 1 | website/scenario | harbor | 45.3 | 55.7 | Did not start | — | 0.00000 |
| 2 | webpage/classic-clashes | original | 32.8 | 35.3 | 0.8160 | — | 0.81597 |
| 2 | webpage/classic-clashes | harbor | 36.4 | 38.9 | 0.8771 | — | 0.87708 |
| 2 | webpage/vouchercodes | original | 18.7 | 21.0 | 0.8940 | — | 0.89405 |
| 2 | webpage/vouchercodes | harbor | 60.4 | 63.4 | 0.9524 | — | 0.95238 |
| 2 | frontend/foerstergroup | original | 28.7 | 40.6 | 0.4961 | 5/5 | 0.74807 |
| 2 | frontend/foerstergroup | harbor | 47.6 | 58.8 | 0.5044 | 5/5 | 0.75220 |
| 2 | frontend/blackbeltacandelectric | original | 28.4 | 41.1 | 0.6906 | 12/12 | 0.84531 |
| 2 | frontend/blackbeltacandelectric | harbor | 15.8 | 30.4 | 0.5314 | 12/12 | 0.76572 |
| 2 | website/scenario | original | 54.8 | 88.4 | 0.4294 | 20/24 | 0.63136 |
| 2 | website/scenario | harbor | 18.2 | 18.4 | Did not start | — | 0.00000 |
| 3 | webpage/classic-clashes | original | 29.6 | 32.3 | 0.8102 | — | 0.81019 |
| 3 | webpage/classic-clashes | harbor | 39.9 | 42.0 | 0.8929 | — | 0.89286 |
| 3 | webpage/vouchercodes | original | 27.2 | 30.5 | 0.8289 | — | 0.82887 |
| 3 | webpage/vouchercodes | harbor | 15.0 | 18.2 | 0.8313 | — | 0.83135 |
| 3 | frontend/foerstergroup | original | 42.8 | 53.1 | 0.6664 | 5/5 | 0.83321 |
| 3 | frontend/foerstergroup | harbor | 25.0 | 35.3 | 0.5960 | 5/5 | 0.79799 |
| 3 | frontend/blackbeltacandelectric | original | 64.2 | 74.7 | 0.7144 | 12/12 | 0.85722 |
| 3 | frontend/blackbeltacandelectric | harbor | 30.2 | 41.9 | 0.6816 | 12/12 | 0.84080 |
| 3 | website/scenario | original | 26.0 | 180.2 | 0.4513 | 14/24 | 0.51734 |
| 3 | website/scenario | harbor | 43.9 | 78.7 | 0.3879 | 12/24 | 0.44397 |

Estimated charges for this cohort total USD 40.90, including USD 36.175 for the admitted trials and USD 4.725 for interrupted generations. Reference replays and model-selection probes are separate. Total time includes setup, deployment, scoring and any grading recovery. Agent time uses the Claude Code duration. Parallel trials overlap.

## Limits

- [First request comparison](paired-runs.md#live-coding-settings). The gateway returned model aliases without immutable snapshots.
- [Privilege sensitivity](paired-runs.md#deployment-diagnostic). Both local runners deploy websites as UID 1000. The released original uses root.
- [Navigation check](paired-runs.md#blackbelt-navigation-check). A missing footer link can block later workflow steps.
- [Scenario navigation check](paired-runs.md#scenario-navigation-check). The login path was available on both sites. Search results differed.
- [Reference calibration](paired-runs.md#reference-checks). Fixed-site results vary across judging calls. The 193 startup checks carry no reward.
