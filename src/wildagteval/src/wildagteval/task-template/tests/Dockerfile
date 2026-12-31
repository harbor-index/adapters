# The separate verifier (task.toml: environment_mode = "separate"). It starts
# clean, receives only the verdict collected from the runtime, and checks it.
FROM python:3.10-slim
COPY test.sh score.py expected.json /tests/
