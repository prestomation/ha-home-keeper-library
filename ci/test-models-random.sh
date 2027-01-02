#!/usr/bin/env bash
# The model tests with random inputs. The argument is the number of runs (default 20).
#
# With `CI` set, Hypothesis loads a profile that uses the same inputs in each run.
# `--hypothesis-profile=default` gives random ones. A failure prints its steps: add
# them as a test.
set -euo pipefail
for run in $(seq 1 "${1:-20}"); do
  echo "Run $run"
  python -m pytest tests/unit/test_*_model.py -q --hypothesis-profile=default \
    -p no:pytest_homeassistant -p no:cacheprovider
done
