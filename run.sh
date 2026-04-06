#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

# Use the virtual env if it exists, otherwise fall back to the system python3
if [ -f ".venv/bin/python3" ]; then
    PYTHON=".venv/bin/python3"
else
    PYTHON="python3"
fi

$PYTHON -m pip install -r requirements.txt -q
$PYTHON -m screencap_cam
