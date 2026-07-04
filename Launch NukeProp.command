#!/bin/bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_ROOT"

if [ ! -x ".venv/bin/python" ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi

. .venv/bin/activate

if [ ! -f ".venv/.deps-installed" ] || [ requirements.txt -nt ".venv/.deps-installed" ]; then
  echo "Installing dependencies..."
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  touch .venv/.deps-installed
fi

exec python run_nukeprop.py
