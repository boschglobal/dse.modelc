#!/bin/sh
# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

set -eu

: "${REPODIR:?REPODIR must name the repository}"
: "${WORKDIR:?WORKDIR must name the test work directory}"
WHEEL_DIR="${WHEEL_DIR:-$REPODIR/extra/python/dist/python}"

for package in boschglobal_dse boschglobal_dse_simulation boschglobal_dse_fmpy; do
    set -- "$WHEEL_DIR"/"$package"-*.whl
    if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
        echo "Expected exactly one $package wheel in $WHEEL_DIR; run make build in extra/python first." >&2
        exit 1
    fi
done

uv venv --python python3.12 "$WORKDIR/.venv"
uv pip install --python "$WORKDIR/.venv/bin/python" \
    --no-deps --no-cache \
    "$WHEEL_DIR"/boschglobal_dse-*.whl "$WHEEL_DIR"/boschglobal_dse_simulation-*.whl "$WHEEL_DIR"/boschglobal_dse_fmpy-*.whl
uv pip install --python "$WORKDIR/.venv/bin/python" \
    "$WHEEL_DIR"/boschglobal_dse-*.whl "$WHEEL_DIR"/boschglobal_dse_simulation-*.whl "$WHEEL_DIR"/boschglobal_dse_fmpy-*.whl

env -u PYTHONPATH "$WORKDIR/.venv/bin/python" -I -c '
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
import sys
import dse
import dse.fmpy
import dse.simulation

assert version("boschglobal-dse")
assert dse.__file__ is None, "dse must remain a shared namespace package"
for module in (dse.fmpy, dse.simulation):
    if not Path(module.__file__).is_relative_to(sys.prefix):
        raise RuntimeError(f"{module.__name__} was not imported from the wheel installation")
'
