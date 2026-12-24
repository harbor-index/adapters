# ALE 2.0 Windows task bundle

Unzip into a new directory on Linux x86-64 with CPython 3.12. From that directory:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --find-links wheels --require-hashes -r harbor-runtime.lock
python -m pip check
cp job.example.yaml job.yaml
```

Edit the copy. The default Volcengine template needs a configured `ve` CLI,
a prepared VM image ID in the task's `environment.docker_image`, and matching
region, zone, subnet, security groups and disk size. A custom
`environment.kwargs.provider` may point to a `module:Class` or `/file.py:Class`
implementing `plugin/agents_last_exam/runtime/cloud/base.py`. Use that provider's own
`provider_params` instead of the Volcengine fields.

Use a disposable Windows desktop with ALE's CUA server, Python 3.12 on PATH,
PowerShell and KiCad 10 with the global footprint table initialized. Allow CUA
access only from the runner; do not expose the unauthenticated service publicly.
Neither a desktop image nor provider credentials are included.

Check the config with `harbor run -c job.yaml --dry-run -y`. The real command,
`harbor run -c job.yaml -y`, provisions a billable VM. Use `nop` for the negative
control, or `oracle` when the bundle contains an independent solution. Check
`verifier/reward.txt`, `artifacts/output/` and `collection.json` in the trial
directory and verify VM release. No model credentials are needed for these controls.

The schematic and task are adapted from [Agents' Last Exam](https://github.com/rdi-berkeley/agents-last-exam),
Yiyou Sun et al., [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Source revisions are recorded in task.toml. The adapter renders Windows paths
and wraps the upstream evaluator; any included solution is an independent replay.
