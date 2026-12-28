#!/bin/sh
set -eu
mkdir -p /logs/artifacts
printf '%s' {solution} > /logs/artifacts/answer.txt
