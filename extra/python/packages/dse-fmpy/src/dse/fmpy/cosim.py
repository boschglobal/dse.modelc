# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""FMPy adapters for the simulator-independent co-simulation runners."""

from collections.abc import Callable
from pathlib import Path

from dse.simulation import Model, Simulation, StepFn


class Fmpy:
    """An FMI 2 co-simulation FMU, loaded with FMPy when the simulation runs."""

    def __init__(self, fmu: str | Path, *, instance_name: str | None = None):
        self.fmu = fmu
        self.instance_name = instance_name

    def __call__(self, simulation: Simulation) -> Model:
        from .fmpy_model import FmpyModel  # FMPy only when needed

        return FmpyModel(self.fmu, instance_name=self.instance_name, simulation=simulation)


def fmpy_cosim(
    fmu: str | Path,
    *,
    end_time: float,
    step_size: float = 0.0005,
    instance_name: str | None = None,
) -> Callable[[StepFn], Callable[[], None]]:
    """Decorator: run the step function on an FMI 2 co-simulation FMU (FMPy)."""

    def decorate(fn: StepFn) -> Callable[[], None]:
        def run() -> None:
            simulation = Simulation(end_time=end_time, step_size=step_size)
            simulation.attach(Fmpy(fmu, instance_name=instance_name))
            with simulation.run(fn):
                pass

        # Do not set __wrapped__: pytest must see a function without arguments.
        run.__name__ = getattr(fn, "__name__", "run")
        run.__doc__ = fn.__doc__
        run.__module__ = fn.__module__
        return run

    return decorate
