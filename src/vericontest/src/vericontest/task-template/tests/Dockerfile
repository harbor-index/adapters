# Verifier environment (task.toml: [verifier] environment_mode = "separate").
# Follows the upstream evaluation image (benchmarks/verus/evaluation/Dockerfile):
# Ubuntu 22.04, Rust 1.94.0, the pinned Verus toolchain, VeriContest's
# evaluator and lynette built by its setup_tools.sh. The agent never runs in
# this container; only /workspace/solution.rs is copied in from the agent's.
#
# Every task has the same tests/ folder (the problem is chosen by
# VERICONTEST_PROBLEM_ID in [verifier.env]), so this image is also built once
# for the whole dataset. Of the problem folders it holds only code_spec.rs,
# the original program each answer is compared against.
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git build-essential python3 \
 && rm -rf /var/lib/apt/lists/*

# Rust 1.94.0 is the toolchain the bundled Verus build expects.
ENV RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:$PATH
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.94.0

ARG VERICONTEST_COMMIT={{upstream_commit}}
RUN git clone --quiet --filter=blob:none --no-checkout https://github.com/HIPREL-Group/VeriContest.git /opt/vericontest \
 && cd /opt/vericontest \
 && git sparse-checkout set --no-cone \
      /benchmarks/verus/toolchain/ \
      /benchmarks/verus/evaluation/ \
      '/benchmarks/verus/problems/*/*/code_spec.rs' \
 && git checkout --quiet "$VERICONTEST_COMMIT" \
 && benchmarks/verus/evaluation/setup_tools.sh \
 && rm -rf .git benchmarks/verus/evaluation/tools/src /opt/cargo/registry /opt/cargo/git

COPY . /tests/
RUN chmod +x /tests/test.sh && rm -f /tests/Dockerfile
