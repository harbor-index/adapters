# Agent environment: Rust 1.94.0 and the Verus toolchain the benchmark pins,
# installed at /opt/verus. Nothing else from the benchmark is in this image:
# no evaluator, no problem folders, no reference proofs. Grading runs in a
# separate container (tests/Dockerfile).
#
# This folder is identical for every task (the program to verify is in
# instruction.md), so Docker and snapshot-based providers such as Daytona
# build it once for all tasks.
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git build-essential python3 \
 && rm -rf /var/lib/apt/lists/*

# Rust 1.94.0 is the toolchain the bundled Verus build expects.
ENV RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:$PATH
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.94.0 \
 && rm -rf /opt/cargo/registry /opt/cargo/git

# Only the Verus toolchain is taken from the pinned upstream commit; the
# checkout is deleted afterwards.
ARG SOURCE_COMMIT={{upstream_commit}}
RUN git clone --quiet --filter=blob:none --no-checkout https://github.com/HIPREL-Group/VeriContest.git /tmp/src \
 && git -C /tmp/src sparse-checkout set --no-cone /benchmarks/verus/toolchain/ \
 && git -C /tmp/src checkout --quiet "$SOURCE_COMMIT" \
 && mv /tmp/src/benchmarks/verus/toolchain /opt/verus \
 && rm -rf /tmp/src

ENV PATH=/opt/verus:$PATH

WORKDIR /workspace
