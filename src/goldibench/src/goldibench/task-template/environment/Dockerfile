FROM ubuntu:24.04

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl xz-utils python3 python3-venv \
    libglib2.0-0t64 libgomp1 libgl1 libegl1 libopengl0 libgtk-3-0t64 \
    libx11-6 libxext6 libxrender1 libxrandr2 libxi6 libxfixes3 \
    libxkbcommon0 libsm6 libice6 libfontconfig1 libdbus-1-3 librsvg2-2 \
    libxkbcommon-x11-0 libxcb-cursor0 libxinerama1 libxcursor1 \
    libasound2t64 libpulse0 libnss3 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /opt/goldibench/requirements.txt
RUN python3 -m venv /opt/goldibench/venv \
    && /opt/goldibench/venv/bin/pip install --require-hashes -r /opt/goldibench/requirements.txt

COPY scripts/setup_darktable.sh scripts/setup_apps.sh /opt/goldibench/scripts/
COPY env/apps.sha256 /opt/goldibench/env/apps.sha256
RUN VE_LOCAL=/opt/goldibench/runtime GOLDIBENCH_DATA=/tmp/goldibench-downloads \
    bash /opt/goldibench/scripts/setup_darktable.sh \
    && rm -rf /tmp/goldibench-downloads \
    && rm /opt/goldibench/runtime/apps/darktable-5.6.2/Darktable-5.6.2-x86_64.AppImage
RUN VE_LOCAL=/opt/goldibench/runtime GOLDIBENCH_DATA=/tmp/goldibench-downloads \
    bash /opt/goldibench/scripts/setup_apps.sh \
    && rm -rf /tmp/goldibench-downloads \
    && find /opt/goldibench/runtime/apps -maxdepth 2 -name '*.AppImage' -delete

COPY goldibench/bench /opt/goldibench/goldibench/bench
COPY LICENSE provenance.json /opt/goldibench/
COPY render_program.py /opt/goldibench/render_program.py
ENV PATH=/opt/goldibench/venv/bin:$PATH \
    PYTHONPATH=/opt/goldibench/goldibench/bench \
    VE_LOCAL=/opt/goldibench/runtime \
    GOLDIBENCH_DATA=/workspace/data \
    OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 BLENDER_THREADS=4
WORKDIR /workspace/task
RUN python -c 'import ops, score' \
    && /opt/goldibench/runtime/apps/darktable-5.6.2/squashfs-root/usr/bin/darktable-cli --version
CMD ["sleep", "infinity"]
