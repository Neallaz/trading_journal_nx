#!/usr/bin/env bash
# Linux / macOS launcher: creates a virtual environment on first run, then starts the journal.
# Usage: ./run.sh [options]     e.g.  ./run.sh --lan      ./run.sh --demo      (see ./run.sh --help)
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
  echo "First run: creating virtual environment..."
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
fi
exec .venv/bin/python dashboard.py "$@"
