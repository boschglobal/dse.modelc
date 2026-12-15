#!/bin/sh
# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

set -eu

: "${WORKDIR:?WORKDIR must name the test work directory}"
if [ "$#" -eq 0 ]; then
    echo "Usage: run.sh <script.py> [args...]" >&2
    exit 1
fi

PYTHON="$WORKDIR/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "Python test environment missing; run setup.sh first." >&2
    exit 1
fi

cd "$WORKDIR"
exec env -u PYTHONPATH "$PYTHON" -I "$@"
