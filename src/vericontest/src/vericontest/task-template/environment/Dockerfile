# VeriContest ProofGen environment, based on the upstream evaluation image
# (benchmarks/verus/evaluation/Dockerfile). This environment is identical for
# every task (the program to verify is in instruction.md), so Docker and
# snapshot-based providers such as Daytona build it once for all tasks.
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git build-essential python3 \
 && rm -rf /var/lib/apt/lists/*

# Rust 1.94.0 is the toolchain the bundled Verus build expects.
ENV RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:$PATH
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.94.0

# Only the Verus toolchain and the evaluator are checked out. The problem
# folders, which hold the reference proofs, are not in the image.
ARG VERICONTEST_COMMIT={{upstream_commit}}
RUN git clone --quiet --filter=blob:none --no-checkout https://github.com/HIPREL-Group/VeriContest.git /opt/vericontest \
 && cd /opt/vericontest \
 && git sparse-checkout set --no-cone /benchmarks/verus/toolchain/ /benchmarks/verus/evaluation/ /leaderboard/release.json \
 && git checkout --quiet "$VERICONTEST_COMMIT" \
 && benchmarks/verus/evaluation/setup_tools.sh \
 && rm -rf .git benchmarks/verus/evaluation/tools/src /opt/cargo/registry /opt/cargo/git

ENV PATH=/opt/vericontest/benchmarks/verus/toolchain:$PATH

WORKDIR /workspace
