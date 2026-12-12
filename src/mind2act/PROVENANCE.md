# Mind2Act World sources

[The source lock](src/mind2act/sources.lock.json) pins the versions, repository revisions and file hashes used to generate the tasks.

| Component | Version | Purpose |
| --- | --- | --- |
| [Mind2Act World](https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/tag/v1.0.7) | v1.0.7 | Official scene loading, physics, task conditions and grading |
| [Scene assets](https://huggingface.co/datasets/Mind2Act-World/mind2act-dev-assets) | `7b93083c3dbca98f0ec447e10e47ac73714b33ba`, release-v1.0.0 | Selected public training scenes |
| [Demonstrations](https://huggingface.co/datasets/Mind2Act-World/mind2act-train) | `b3e406ebfd39ef8fca781101f2e5cd80503f9211` | Sources for fixed oracle actions |
| [HTTP runtime](https://github.com/Mind2Act-Benchmark/mind2act-harbor) | `e259d15bcf476e51d0d6b41128eff49407fc58a0` | Simulator service, device SDK, build recipes and upstream task templates |
| [Harbor](https://github.com/harbor-framework/harbor/tree/a215bfa03ccc026d22a0f11d5d6c51a8a46f0510) | 0.26.0 | Task execution and independent verification |
| [Isaac Sim](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/) | 5.1.0 | GPU simulation |

## Task generation

The [catalog](src/mind2act/catalog.json) maps each task and difficulty to one public instance, layout hash and source demonstration. The [parity manifest](src/mind2act/parity-selection.json) selects five of these layouts. Each logical task has the same generated contents in both datasets.

The [layout compatibility manifest](src/mind2act/spec-compatibility.json) specifies the nine scoring-version label updates. Only the value of `/config/scoring_version` changes. Preparation verifies the original and derived file hashes and rejects any other change.

## Runtime

The adapter preserves the HTTP runtime's instruction template and official score conversion. Its Compose configuration separates the GPU simulator from the agent, restricts network access and configures a separate verifier. The build patch pins the base images and client dependencies, validates interpolation inputs and raises the oracle-only row limit to 8,192. The agent retains the normal 300-row action limit. The client and proxy timeouts allow a complete trajectory to run in one request.

## Oracle actions

The fixed action bundle consists of a manifest and 90 trajectory files. Its manifest SHA-256 is `151a10d5eb06b6842ce808bbabf05dff424aae3f2531e9c2e59850d6dbbb110e`. Each entry records the instance, layout and action hashes, row count and provenance.

Of the 90 trajectories, 76 preserve the public demonstration actions. Fourteen use offline adjustments with simulator feedback. They cover CP05, CP09, CP10 and DR4 at all three difficulties, E1/hard and PR2/medium. The oracle executes fixed targets without privileged feedback. See the [component notices](NOTICE.md).
