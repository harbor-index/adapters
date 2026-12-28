# Windows KiCad task bundle

## Build from the adapter checkout

From `src/agents-last-exam`, first export the public PCB task with a prepared VM image ID. Use Linux x86-64 and CPython 3.12 to download the platform-specific wheels. The standalone builder accepts only a public VM export, not gated data or a container-only task.

```sh
TASK=../../datasets/agents-last-exam/ale-engineering-pcb-layout-kicad-1
python3.12 -m pip download --only-binary=:all: --no-deps --require-hashes \
  -r harbor-runtime.lock -d /tmp/ale-wheels
python3.12 scripts/build_bundle.py --task "$TASK" \
  --wheelhouse /tmp/ale-wheels --output /tmp/ale-pcb.zip
```

The ZIP contains the exported task under `datasets/agents-last-exam/`, a job template, pinned wheels, adapter source for the VM plugin, and `VERSION.json`. Do not redistribute provider-specific image details or private solutions. If using a local replay, the builder includes only the declared PCB output, not arbitrary files in the local solution folder.

## Run from an extracted bundle

Unzip into a new directory on Linux x86-64 with CPython 3.12. From that directory:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --find-links wheels --require-hashes -r harbor-runtime.lock
python -m pip check
cp job.example.yaml job.yaml
```

Edit the copy. The default Volcengine template needs the provider CLI (`ve`), a matching Windows image, region, zone, subnet, security groups and disk size. For an external VM provider, replace the provider name and parameters with a `module:Class` or `/file.py:Class` implementing `VmProvider` (see `plugin/agents_last_exam/runtime/cloud/base.py` in the ZIP). Provider tools and credentials are not included. Offline installation does not imply offline model access or network isolation.

Use two fresh Windows desktops per trial, in sequence, with ALE's CUA server, Python 3.12, PowerShell and KiCad 10 (CLI, Python bindings, official footprints and an initialized global footprint table). Only allow the runner to reach CUA via private networking or a trusted tunnel. Never expose it publicly.

Check the configuration with `harbor run -c job.yaml --dry-run -y`. The real command, `harbor run -c job.yaml -y`, provisions billable VMs. The public Oracle uses no model credentials. To run the empty-output control, select `nop` instead. Check the score, `verifier/scorer.json`, artifact manifest, `collection.json` and deletion of both VMs.

The schematic and task are adapted from [Agents' Last Exam](https://github.com/rdi-berkeley/agents-last-exam), Yiyou Sun et al., [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Source revisions are recorded in task.toml.
