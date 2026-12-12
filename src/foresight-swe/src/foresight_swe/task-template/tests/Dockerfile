FROM {docker_image}

# Refresh upstream runner helper scripts pinned to Foresight-SWE commit {upstream_commit}
# (matches upstream evaluation/foresight.py::_refresh_helpers).
COPY helpers/ /usr/local/bin/
RUN chmod +x /usr/local/bin/*.sh /usr/local/bin/*.py 2>/dev/null || true

# Bundle frozen verifier scripts and task specification into /tests.
COPY test.sh grade.py task_spec.json /tests/
RUN chmod +x /tests/test.sh /tests/grade.py
