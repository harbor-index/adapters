# Agent image of NextUnit-Bench {{DATASET}} fold {{FOLD}}.
# /workspace holds what the paper's agents saw: task.md, info.md and the development view of this fold (read-only);
# the agent delivers artifact.py, resources.json and its files into /workspace. Hidden units are not in this image.
{{COMMON_STAGES}}

FROM data AS devview
RUN /opt/tools/bin/python -m nextunit.eval export-dev --dataset '{{DATASET}}' --fold {{FOLD}} \
      --prepared /data/prepared --out /data/devview

FROM runtime AS agent
COPY --from=devview /data/devview/ /workspace/
COPY --from=source /opt/nextunit-bench/nextunit/runner/compute_mcp.py /opt/compute-tools/compute_mcp.py
COPY tools/ /opt/compute-tools/
# The upstream module docstring describes the evaluation setting; the tools (names, descriptions, schemas) are kept.
RUN /opt/runtime/bin/python /opt/compute-tools/strip_docstring.py /opt/compute-tools/compute_mcp.py \
    && rm /opt/compute-tools/strip_docstring.py \
    && chmod -R a-w /workspace/development /workspace/task.md /workspace/info.md \
    && chmod 755 /opt/compute-tools && chmod 644 /opt/compute-tools/*.py
ENV PATH=/opt/runtime/bin:$PATH
WORKDIR /workspace
