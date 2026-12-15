# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

ARG PYTHON_IMAGE=ghcr.io/astral-sh/uv:python3.12-bookworm
FROM ${PYTHON_IMAGE} AS python

FROM ghcr.io/boschglobal/dse-testscript:latest

COPY --from=python /usr/local/ /usr/local/

RUN python --version && uv --version && testscript -h

WORKDIR /repo
ENTRYPOINT ["/usr/local/bin/testscript"]
