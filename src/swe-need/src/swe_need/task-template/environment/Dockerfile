{{runtime_stage}}FROM --platform=linux/amd64 {{image}}
{{runtime_copy}}WORKDIR /src
USER root
COPY base.tar.gz /tmp/swe-base.tar.gz
COPY run.sh /tmp/swe-sync
RUN set -eu; mkdir -p /mnt/wt /submission; \
    tar -xzf /tmp/swe-base.tar.gz -C /mnt/wt; \
    PG_WORKDIR=/src bash /tmp/swe-sync shell -c true; \
    (cd /mnt/wt; \
      find . \( -type f -o -type l \) -print0 > /tmp/swe-tracked; \
      find . \( -name node_modules -o -name target -o -name .venv \) -prune -print0 > /tmp/swe-fixtures; \
      tar -cf /tmp/swe-fixtures.tar --null -T /tmp/swe-fixtures); \
    tar -xf /tmp/swe-fixtures.tar -C /src; \
    rm -rf /mnt/wt /tmp/swe-base.tar.gz /tmp/swe-sync /src/.git; \
    git init -q .; \
    git --literal-pathspecs add -f --pathspec-from-file=/tmp/swe-tracked --pathspec-file-nul; \
    git add -A; \
    rm -f /tmp/swe-tracked /tmp/swe-fixtures /tmp/swe-fixtures.tar; \
    GIT_AUTHOR_DATE=2026-01-01T00:00:00Z GIT_COMMITTER_DATE=2026-01-01T00:00:00Z \
      git -c user.name=base -c user.email=base@localhost commit --quiet -m base; \
    git rev-parse HEAD > /opt/swe-base
