#!/bin/bash
set -euo pipefail

# The reference itinerary was assembled from the same database the agent queries
# (see oracle/solve.py in the adapter) and is graded like any other submission.
cp "$(dirname "$0")/travel_plan.txt" /app/travel_plan.txt
