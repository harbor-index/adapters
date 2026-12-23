# Verifier image of NextUnit-Bench {{DATASET}} fold {{FOLD}} (Harbor separate verifier environment).
# It holds the fold's hidden units with their labels, the pinned evaluator and the predictors' runtime.
# The agent never runs in this image; the agent's image (environment/Dockerfile) holds the development view only.
{{COMMON_STAGES}}

# Keep only the hidden units of this fold, laid out as a prepared-data root for the evaluator.
FROM data AS hidden
RUN /opt/tools/bin/python - <<'PY'
import shutil
from pathlib import Path
from nextunit import definition
from nextunit.data import layout
dataset, fold, source, target = '{{DATASET}}', {{FOLD}}, Path('/data/prepared'), Path('/data/hidden')
for unit in definition.units(dataset, fold, 'hidden'):
    shutil.copytree(layout.unit_dir(source, dataset, unit), layout.unit_dir(target, dataset, unit))
print(len(definition.units(dataset, fold, 'hidden')), 'hidden units')
PY

FROM runtime AS verifier
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap util-linux \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --uid 10001 nextunit-predictor
COPY --from=source /opt/nextunit-bench /opt/nextunit-bench
COPY --from=hidden /data/hidden /opt/nextunit/prepared
RUN cd /opt/nextunit-bench/nextunit/benchmark && sha256sum -c --strict --quiet MANIFEST.sha256 \
    && PYTHONPATH=/opt/nextunit-bench /opt/runtime/bin/python -m nextunit.sandbox runtime --venv /opt/runtime --out /opt/nextunit/runtime.json \
    && find /opt/nextunit/prepared -name labels.csv -exec chmod 600 {} + \
    && chmod 700 /opt/nextunit /opt/nextunit/prepared && chmod 644 /opt/nextunit/runtime.json
COPY . /tests/
RUN chmod 700 /tests && chmod +x /tests/test.sh
WORKDIR /tests
