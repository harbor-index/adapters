# GameLogicBench paired runs

Each side ran 24 tasks in each of three rounds. All 144 scored trials are fresh. The six-task calibration on each side is separate. The native launcher explicitly disabled web search and enabled unified execution after calibration to match Harbor. The same launch configuration was used for all three scored rounds. The gateway exposed gpt-5-mini without a dated snapshot. Backend revision stability remains unverified.

| Task pass rate (%) | Original mean ± sample SEM | Harbor mean ± sample SEM | Ranges overlap |
| --- | ---: | ---: | --- |
| GameLogicBench | 15.2778 ± 2.7778 | 12.5000 ± 4.1667 | True |
| GameLogicBench/atom | 26.6667 ± 3.3333 | 23.3333 ± 6.6667 | True |
| GameLogicBench/combo | 12.5000 ± 7.2169 | 8.3333 ± 4.1667 | True |
| GameLogicBench/repo | 0.0000 ± 0.0000 | 0.0000 ± 0.0000 | True |

Each result file contains per-task binary rewards, timestamps and hashes of the original records. The aggregate uses the unrounded round percentages. A task passes when every scenario and seed passes. The earlier mixed comparison contributes no scores. Tool cost fields, where present, are estimates, and the actual billed amount is unknown. The Oracle file is the previously recorded run on the submitted dataset.

Raw workspaces, credentials, private judge cases and agent conversations are excluded. The trial hashes support a controlled comparison with retained private files.

## Additional checks

The two evaluators disagreed on the whole-task scores for 6 pairs of independently generated answers. Replaying each answer in the opposite evaluator reproduced 218/218 scenario and seed verdicts. These replays add no model attempts to the comparison.

The two native atom_hitstun_recovery records in rounds 1 and 2 finished before the host launch time according to the guest clock. The VM clock lagged by about 70 seconds. Host creation times, content hashes and concurrent observations are included in the timing receipts. The original timestamps and scores are unchanged. The first stage's offline checker was updated to verify receipts. The execution driver, image and task hashes stayed fixed. A 90-second delay followed stage creation in round 3. The worker resumed only tasks that had never started.

The trials.json files contain selected raw fields for every scored attempt. We omit connection details, private paths, generated code and hidden scenario identities. The six machine-readable result files in results_collection contain the corresponding per-task scores and hashes. The 12 pilot attempts are separate.
