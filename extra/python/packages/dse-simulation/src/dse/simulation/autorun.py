# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Script entrypoint support for simulation runners."""

from collections.abc import Callable


def run[Result](runner: Callable[[], Result]) -> Result:
    """Execute a configured simulation runner and return its result."""
    return runner()


def autorun[Result](runner: Callable[[], Result]) -> Callable[[], Result]:
    """Run immediately when defined in ``__main__``; do nothing on import.

    Apply outermost, above the simulation runner decorator. Any helpers used
    by the runner must already be defined.
    """
    if runner.__module__ == "__main__":
        run(runner)
    return runner
