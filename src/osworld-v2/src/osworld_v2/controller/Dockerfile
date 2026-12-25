# Base image for the controller sidecar: upstream code and dependencies, unmodified,
# plus the daemon that attaches upstream's environment to the VM service.
# Build context is assembled by `main.py --build-controller-image`.
# Ubuntu 24.04 LTS, the release upstream recommends for the host its scorers run on
# (docs/PUBLIC_EVALUATION_GUIDELINE_v2.1.md:24), pinned.
FROM ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

ENV DEBIAN_FRONTEND=noninteractive
# Programs upstream's scorers run where they score, outside its Python environment, which upstream's
# documents do not list; from Ubuntu 24.04's own archive. ffmpeg and ffprobe are not installed here:
# upstream's own osworld-ffmpeg package puts its pinned 7.0.2 builds into the Python environment.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git software-properties-common gpg-agent \
      imagemagick tesseract-ocr tesseract-ocr-eng python3-numpy python3-scipy \
    && rm -rf /var/lib/apt/lists/*
# Ubuntu 24.04 has no FreeCAD package; FreeCAD's maintainers publish one for it, which installs where
# upstream's scorers look for FreeCAD by default (/usr/bin/python3 with /usr/lib/freecad/lib). Pinned.
ARG FREECAD_VERSION=2:0.21.2+dfsg1~202407140123~ubuntu24.04.1
RUN add-apt-repository -y ppa:freecad-maintainers/freecad-stable \
    && apt-get update && apt-get install -y --no-install-recommends "freecad=${FREECAD_VERSION}" \
    && rm -rf /var/lib/apt/lists/*
# What upstream's locked environment needs from the system: its lock file has evdev (through pynput) only
# as source code, so installing it compiles evdev with a C compiler, Python's headers and the kernel's
# headers; and opencv-python loads OpenGL and GLib.
RUN apt-get update && apt-get install -y --no-install-recommends build-essential python3-dev linux-libc-dev \
      libgl1 libglib2.0-0t64 \
    && rm -rf /var/lib/apt/lists/*

# uv, using Ubuntu's Python 3.12, the version upstream's checkout names.
COPY --from=ghcr.io/astral-sh/uv:0.12.11 /uv /uvx /usr/local/bin/
ENV UV_PYTHON=/usr/bin/python3.12 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy

WORKDIR /osworld
COPY osworld/pyproject.toml osworld/uv.lock ./
COPY osworld/packages ./packages
RUN uv sync --frozen --no-install-project || uv sync --frozen
COPY osworld/ ./
RUN uv sync --frozen
COPY daemon.py checked_setup.py /
RUN mkdir -p /result /assets /task
ENV OSWORLD_FILE_BASE_URL=/assets PYTHONPATH=/osworld PYTHONUNBUFFERED=1
# --no-sync: use the environment built above as it is. Without it uv rebuilds two local
# packages at every start, which needs the network.
CMD ["uv", "run", "--frozen", "--no-sync", "python", "/daemon.py"]
