# Experimental scope

The [original adapter submission](https://github.com/harbor-framework/adapters/pull/156) proposed a fixed 16-task split with 8 Java and 8 Python instances. The upstream dataset, evaluation modules and image digests are fixed. Run from a trusted checkout of the exact revision, as both grading implementations execute the benchmark's per-task test-log parsers.

The recorded runs used Claude Code 2.1.346 with DeepSeek-V4.1-Flash-1017. Both sides use the same instruction, the same base snapshot and the same tool settings. The agent is isolated from the internet after setup. The verifier has its own fresh container with network access for dependencies. Each side requests four CPU cores and 8 GiB RAM with one hour for the agent and two hours for testing. The original runner installs Claude Code during image build. Harbor installs it during setup.

The runtime files in this directory extract the measured Modal path from the local driver, remove machine paths and expose the local gateway origin as an environment variable. They do not redistribute the benchmark's evaluators. The 48 original-side task image recipes and instructions were checked against the archived runs. The gateway label, agent version, counts, pilot exclusions and retry are documented with the submitted results.
