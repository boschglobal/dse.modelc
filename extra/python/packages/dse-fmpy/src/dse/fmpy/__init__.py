# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Run FMI 2 co-simulation FMUs with FMPy (imported only when a model is opened)."""

from .cosim import Fmpy, fmpy_cosim

__all__ = ["Fmpy", "fmpy_cosim"]
