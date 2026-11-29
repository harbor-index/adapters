#!/bin/bash
# Oracle Builder: {{DELIVERY_NOTE}}
# It goes through upstream's dev controller like any Builder submission: validated, submitted, evaluated on the dev
# cases; when the session ends the evaluator freezes it and scores it on the held-out cases.
set -uo pipefail
{{DELIVERY}}
until validate_dev_candidate > /tmp/validate.json; [ $? -ne 3 ]; do :; done
cat /tmp/validate.json
submit_dev_candidate --wait > /tmp/submit.json
while [ $? -eq 3 ]; do submit_dev_candidate --await-only > /tmp/submit.json; done
cat /tmp/submit.json
