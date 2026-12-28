# syntax=docker/dockerfile:1
# Verifier image: upstream's executor image, upstream's scorer and this task's replay datasets.
# Analysis code runs here as an unprivileged user; everything it must not read is owned by root
# with no access for other users.
# Begin: upstream's executor image, built from its pinned source.
# Upstream's executor image, built from the checksummed archive of commit {upstream_commit}.
# The first stage fetches and checks the archive of the pinned commit; the second is upstream's executor/Dockerfile with its COPY lines pointed at that archive.
FROM python:3.12-slim@sha256:423ed6ab25b1921a477529254bfeeabf5855151dc2c3141699a1bfc852199fbf AS upstream-source
ADD --checksum=sha256:{upstream_archive_sha256} https://github.com/BradSegal/TrialAgentBench/archive/{upstream_commit}.tar.gz /tmp/upstream.tar.gz
RUN mkdir /upstream && tar -xzf /tmp/upstream.tar.gz -C /upstream --strip-components=1

FROM python:3.12-slim@sha256:423ed6ab25b1921a477529254bfeeabf5855151dc2c3141699a1bfc852199fbf

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    R_ENVIRON_USER=/dev/null \
    R_PROFILE_USER=/dev/null

# The release executor is one immutable Python/R environment. Debian package
# resolution uses the dated snapshots recorded by the pinned base image.
RUN sed -i \
        -e 's|URIs: http://deb.debian.org/debian$|URIs: http://snapshot.debian.org/archive/debian/20260623T000000Z|' \
        -e 's|URIs: http://deb.debian.org/debian-security$|URIs: http://snapshot.debian.org/archive/debian-security/20260623T000000Z|' \
        /etc/apt/sources.list.d/debian.sources \
    && printf 'Acquire::Check-Valid-Until "false";\n' > /etc/apt/apt.conf.d/99snapshot

# Direct R
# dependencies are version-pinned; the runtime probe records the complete
# transitive Debian, Python, and R package inventories. The local image digest
# is recorded separately so execution remains bound to the attested image.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        r-base-core=4.5.0-3 \
        r-recommended=4.5.0-3 \
        r-cran-jsonlite=1.9.1+dfsg-1 \
        r-cran-sandwich=3.1-1-1 \
        r-cran-survey=4.4-2-2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=upstream-source /upstream/executor/requirements.lock /tmp/requirements.lock
COPY --from=upstream-source /upstream/executor/wheels /tmp/wheels
COPY --from=upstream-source /upstream/executor/r-package /tmp/trialagentbenchR
COPY --from=upstream-source /upstream/executor/parquet_to_csv.py /opt/trialagentbench/parquet_to_csv.py

# Participant code runs as a non-root user and must read the parquet bridge
# whatever the checkout umask. COPY --chmod would also strip search permission
# from the created /opt/trialagentbench directory, so the mode is set here.
RUN cd /tmp \
    && pip install --no-cache-dir --require-hashes -r requirements.lock \
    && R CMD INSTALL --no-byte-compile trialagentbenchR \
    && rm -rf requirements.lock wheels trialagentbenchR \
    && chmod 0644 /opt/trialagentbench/parquet_to_csv.py

WORKDIR /workspace
# End: upstream's executor image.

# Upstream's packages at the pinned commit, outside the analysis interpreter's module path. pip
# builds them from the checksummed archive of the stage above (the sources are mounted, not
# copied, so no layer holds them) and writes the metadata that upstream's `__version__` reads.
RUN --mount=type=bind,from=upstream-source,source=/upstream,target=/tmp/upstream,rw \
    pip install --no-cache-dir --no-deps --root-user-action=ignore --target /opt/trialagentbench/lib \
        /tmp/upstream /tmp/upstream/verifier /tmp/upstream/clinical-data
# The image's environment, which the worker of a code session is started with, and the `docker`
# command upstream's session calls to start that worker.
RUN env | grep -E '^(PATH|LANG|GPG_KEY|PYTHON_VERSION|PYTHON_SHA256|PIP_DISABLE_PIP_VERSION_CHECK|PYTHONDONTWRITEBYTECODE|PYTHONUNBUFFERED|R_ENVIRON_USER|R_PROFILE_USER)=' > /etc/executor.env
COPY --chmod=0755 docker.py /usr/local/bin/docker

# The public replay bank at the pinned data revision: its manifest, its records (all tasks; the
# manifest binds their digest) and this task's 30 datasets only.
ADD --checksum=sha256:{bank_manifest_sha256} {bank_url}/manifest.json /opt/trialagentbench/bank/manifest.json
ADD --checksum=sha256:{bank_records_sha256} {bank_url}/records.jsonl /opt/trialagentbench/bank/records.jsonl
ADD --checksum=sha256:{bank_task_sha256} {bank_url}/tasks/{task_id}.zip /tmp/replay-bank-task.zip
RUN set -eu; \
    python -c "import zipfile; zipfile.ZipFile('/tmp/replay-bank-task.zip').extractall('/opt/trialagentbench/bank/tasks')"; \
    rm /tmp/replay-bank-task.zip; \
    test -d /opt/trialagentbench/bank/tasks/{task_id}/01; \
    mkdir -p /var/lib/trialagentbench/tmp; \
    chown -R root:root /opt/trialagentbench /var/lib/trialagentbench; \
    chmod -R go-rwx /opt/trialagentbench/bank /opt/trialagentbench/lib /var/lib/trialagentbench

# The verifier's image alone (environment_mode = "separate"): the agent's image has none of these.
COPY . /tests/
RUN set -eu; \
    rm -f /tests/Dockerfile /tests/docker.py; \
    chown -R root:root /tests; \
    chmod -R go-rwx /tests; \
    chmod 0700 /tests/test.sh; \
    rm -rf /workspace; \
    mkdir /workspace

WORKDIR /
