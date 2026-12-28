# Windows CLI replay only. Pass --build-arg KICAD_BASE=<your KiCad 10 image>
# when building the VM export. Desktop trials use the VM image in task.toml.
$base
ENV HARBOR_GUEST_PYTHON=python.exe
WORKDIR $workdir
COPY input/ input/
COPY software/ software/
COPY preflight.py ./
