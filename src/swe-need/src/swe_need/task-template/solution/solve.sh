#!/bin/bash
set -eu
cd /src
git apply --recount --whitespace=nowarn /solution/reference.patch
