#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 pilot.py replay /logs/verifier/run --trajectory /logs/artifacts/trajectory.json
cp /logs/verifier/run/score.txt /logs/verifier/reward.txt
