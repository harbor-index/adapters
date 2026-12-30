FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
ENV PATH="/opt/lean/bin:${PATH}" LEAN_NUM_THREADS=2 RAYON_NUM_THREADS=2
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git python3 zstd build-essential ripgrep \
    && useradd --create-home --uid 1100 prover && mkdir /opt/lean
RUN set -eu; case "$(dpkg --print-architecture)" in \
    amd64) suffix=linux; digest=0de337b3420f5bc5260bbf396beb8431fe18cb447534b1831966550b253a8832 ;; \
    arm64) suffix=linux_aarch64; digest=b58495fc2fa17c34f766c762493d87b97e4f6ec612fabb989aca5b1cddec1cdc ;; \
    *) exit 1 ;; esac; \
    curl -fsSL --retry 3 "https://github.com/leanprover/lean4/releases/download/v4.27.0-rc1/lean-4.27.0-rc1-${suffix}.tar.zst" -o /tmp/lean.tar.zst; \
    echo "$digest  /tmp/lean.tar.zst" | sha256sum -c -; \
    tar --zstd -xf /tmp/lean.tar.zst --strip-components=1 -C /opt/lean; \
    rm /tmp/lean.tar.zst; \
    ln -s /opt/lean/bin/lake /usr/local/bin/lake; \
    ln -s /opt/lean/bin/lean /usr/local/bin/lean
RUN set -eu; case "$(dpkg --print-architecture)" in \
    amd64) arch=x86_64; digest=2cbc40ca214227a0e536721c021bad719a802dd86b1f2d8989571efafbfbd3d1 ;; \
    arm64) arch=aarch64; digest=26eb775436883e3d5cdad27af35b9c37212c73106316863ea1fc5f8ec2cc9de4 ;; \
    *) exit 1 ;; esac; \
    curl -fsSL --retry 3 "https://github.com/digama0/leangz/releases/download/v0.1.16/leantar-v0.1.16-${arch}-unknown-linux-musl.tar.gz" -o /tmp/leantar.tgz; \
    echo "$digest  /tmp/leantar.tgz" | sha256sum -c -; \
    mkdir -p /root/.cache/mathlib; cd /root/.cache/mathlib; \
    tar -xzf /tmp/leantar.tgz --strip-components=1; \
    mv leantar leantar-0.1.16; rm /tmp/leantar.tgz
WORKDIR /opt/project
COPY project/ ./
COPY fetch_deps.py ./
RUN python3 fetch_deps.py && lake exe cache get && \
    printf 'import Mathlib\nexample : 2 + 2 = 4 := by norm_num\n' > /tmp/probe.lean && \
    lake env lean /tmp/probe.lean && chmod -R a+rX,go-w /opt/project
# Agent workspace
WORKDIR /work
RUN chown prover:prover /work
COPY --chown=prover:prover input/ /work/
USER prover
RUN cd /opt/project && lake env lean /tmp/probe.lean
