# Mind2Act World sources

[Source lock](src/mind2act/sources.lock.json) · [Task catalog](src/mind2act/catalog.json) · [Parity instances](src/mind2act/parity-selection.json)

| Component | Pinned version | Role |
| --- | --- | --- |
| [Mind2Act World](https://github.com/Mind2Act-Benchmark/Mind2Act_World/tree/ce6c471c55ccf180ebed2e6499d0cafff334b6ef) | v1.0.7 | Scene loading, physics rules, termination, budgets and scoring |
| [Scene assets](https://huggingface.co/datasets/Mind2Act-World/mind2act-dev-assets/tree/97fa5d1210eb07f0fe327de8bf9249dd86fa1ebe/release-v1.0.2) | release-v1.0.2 | Public training layouts with 640 × 480 P2 head cameras |
| [Demonstrations](https://huggingface.co/datasets/Mind2Act-World/mind2act-train/tree/b3e406ebfd39ef8fca781101f2e5cd80503f9211) | b3e406e | Source demonstrations identified by layout and hash |
| [Action archive](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) | fe10b9e | Manifest and 90 fixed 14D action files |
| [HTTP runtime and device SDK](src/mind2act/runtime/ATTRIBUTION.md) | e259d15bcf476e51d0d6b41128eff49407fc58a0 | Bundled simulator, SDK and image build inputs |
| [Harbor](https://github.com/harbor-framework/harbor/tree/956fcb575dcc0cc21810c18445f68f38a4efb22a) | 0.28.0 | CLI, agents, Docker environment and independent verifier |
| [Isaac Sim](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/) | 5.1.0 | GPU simulation |

## Integrity checks

The adapter checks both release metadata files before trusting the archive checksums. The pinned [release](https://huggingface.co/datasets/Mind2Act-World/mind2act-dev-assets/tree/97fa5d1210eb07f0fe327de8bf9249dd86fa1ebe/release-v1.0.2) and the [default branch at 395a3b08](https://huggingface.co/datasets/Mind2Act-World/mind2act-dev-assets/tree/395a3b083119cedf12780dc227341da900bc40d0/release-v1.0.2) have the same Git tree object `1ae4a779de2b90e9bf775a89fec12190f66176ce` for `release-v1.0.2/`. Their histories diverge. Fetch the pinned revision and verify the file digests. The adapter then verifies the official wheel, [evaluator inventory](src/mind2act/evaluator-files.json), selected scene hashes and asset references. The [compatibility manifest](src/mind2act/spec-compatibility.json) identifies the PR4–PR6 layouts that need the scoring-version label accepted by the evaluator. It preserves source and runtime hashes independently.

For the replay archive the adapter verifies the archive hash, manifest hash, file count and each action file's SHA-256. It validates every action row, including gripper range, finite joint values, row count and HTTP size limits. Each solution's `provenance.json` distinguishes unchanged demonstrations from offline adaptations. Privileged simulator measurements used to prepare 14 sequences are absent during replay. There is no online expert controller.

## Runtime changes

The [runtime inventory](src/mind2act/sources.lock.json) covers the distributed files. The adapter pins build inputs and client dependencies, validates interpolation dimensions and raises only the gated replay request cap to 8,192 rows. The agent trajectory limit remains 300 rows. The original Mind2Act World infrastructure contributors retain credit for the HTTP service, SDK and task templates.

The measured comparison used the same images on both sides. The current simulator also writes the parsed joint switch, IP binding, tick override and task and effective limits into the outcome. The verifier checks these fields before writing a reward. The model evidence identifies the settings recorded by the runner at the time. The new GPU control receipts independently report the simulator-side fields. The scene release changes P2 across its three difficulties. No parity instance changed.

The task package omits simulator binaries and scenes. Prepare the public files and build both images with the [adapter instructions](README.md). Keep GPU selection, local bind paths, simulator tokens and provider credentials outside task directories.

The measured simulator differed from r2 only in the post-episode execution record across the inventoried source files. The r3 source update serializes startup paths safely, guards log writes and validates positive tick overrides. The other runtime edits cover formatting, error typing, resource handling, initialization of the public device description and the equivalent dictionary return in inverse kinematics. The SDK files in the client and simulator were compared byte for byte within each version. For the r3 controls, the client reused the local measured client layer with the pinned device directory copied to `/opt/devices/`. The complete client Dockerfile installs the same pinned dependencies. Fresh builds can have different local image IDs.

We checked the client independently using a network-disabled build from the pinned Python base, signed Debian packages, the public CLI package verified against its npm SHA-512 digest and the pinned Python wheels. The CLI executable and the installed files in the four locked Python distributions match across the measured client, the r3 control client and this rebuild. The device files in the rebuild match the six r3 SDK files. The operating system layers can differ.

## r4 GPU verification

The simulator image was built offline from the existing Isaac Sim 5.1 base with the current server and device sources. The client used the independently verified Debian package cache, CLI binary and Python wheels described above with the current six device files. Local builds used disabled build networking. The standard online build path was not exercised end to end on this host. The public data was mounted via an external read-only Docker volume. The offline evidence links continue to identify their original builds.

## Robot description and client kinematics

The client image and device download contain the X5 robot description and kinematic helpers. Source identifiers are kept here, outside the agent environment.

Public ARX X5 robot geometry from fixed Mind2Act asset release e50e5baa22cf5a96b70ddd86e0d6b3f9d2fd05a0, shared/robots/x5.
The benchmark profile traces the robot to RoboDojo assets
35efbc7dedfdbeeb6e95fb749bd885d73d483e41 (Apache-2.0).
X5A.urdf SHA256: 7aaa308a1a5b6a213d914db86ba09ddd6252f25cb498ac9a148bfa6c7166a423
Only the URDF is shipped as robot geometry.
No task scene, instance, scorer, object pose or reference policy is included.

public_fk.py is copied unchanged from mind2act-eval commit
fdcab83c7e629b20d520cb521f2a1cce0ab87027,
src/mind2act_eval/adapters/roboprobe_kinematics.py.
robot_kinematics.py adds an explicit client-side scipy least-squares IK helper.
