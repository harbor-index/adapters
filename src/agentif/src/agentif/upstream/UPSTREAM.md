# Vendored upstream files

Copied byte-for-byte from https://github.com/THU-KEG/AgentIF at commit
`1a117691c518b88376dddf80e227ea8a4b3ec0b3`. Do not edit them. `tests/test_upstream_pins.py`
checks the hashes below.

| File | Upstream path | sha256 |
|------|---------------|--------|
| `code4eval/0.prediction_api.py` | `code4eval/0.prediction_api.py` | `0809d32c3b588bd70636b7dee0ce9fad4251eadc5acc929376b513763d30941c` |
| `code4eval/1.evaluation_api.py` | `code4eval/1.evaluation_api.py` | `7583df514508bc4c72eeb92b5b7755a41386e9d7fc58bc4f28a8532f4e2740b1` |
| `code4eval/model.py` | `code4eval/model.py` | `f45192401b2e84115a4f2d2bafe0fc47df4af8ab142c6bfda65dee93d29a50fe` |
| `code4eval/cache.py` | `code4eval/cache.py` | `f9c88e9ea7e472e80b123df0a9b9d4bc2fc87c1cb4eebcc1cb84cf262d497a6c` |
| `judge_gpt-5.6-luna.yaml` | `judge_configs/gpt-5.6-luna.yaml` | `f8f7a40af55399e17502f97cadfbe3170b2daaf93be6b77b7251e3291467246d` |
| `LICENSE` | `LICENSE` (Apache-2.0, code) | `84067e79e49989ea3ec83b6ae0f16aed70927a6ce5d2d3c529035e542094a371` |
| `DATA_LICENSE` | `data/LICENSE` (CC BY 4.0, data) | `bae01229bd01153a7fe3305da9c970047d2b2bd6c807b2ed13858906e97c1abf` |

The dataset itself (`data/eval.json`, 45.9 MB) is not vendored. `main.py` downloads it from the
same commit and checks sha256 `bab4bb092a338bc27743075c4975c4d4114288319da993a6ba51bec690e47361`.

Changes made by the adapter (CC BY 4.0 "indicate if changes were made"): each instruction is
split into its own Harbor task. The `input` messages are rendered into `instruction.md` for CLI
agents and shipped unchanged as `messages.json`. The full upstream record (input + constraints)
is shipped unchanged as the verifier's `reference.json`. No instruction, constraint or checker
is edited.
