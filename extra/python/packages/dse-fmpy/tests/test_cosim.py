# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Contract checks for the extracted FMPy adapters (no FMU required)."""

from unittest.mock import patch

import pytest

from dse.fmpy import Fmpy, fmpy_cosim
from dse.simulation import Simulation, run


class Counter:
    def __init__(self, simulation):
        self.sim = simulation
        self.closed = False

    def step(self):
        self.sim.time += self.sim.step_size

    def close(self):
        self.closed = True


def test_factory_forwards_path_and_step_size():
    simulation = Simulation(step_size=0.25)
    with patch("dse.fmpy.fmpy_model.FmpyModel") as model:
        assert Fmpy("model.fmu")(simulation) is model.return_value
    model.assert_called_once_with("model.fmu", instance_name=None, simulation=simulation)


def test_factory_forwards_instance_name():
    simulation = Simulation()
    with patch("dse.fmpy.fmpy_model.FmpyModel") as model:
        Fmpy("model.fmu", instance_name="controller")(simulation)
    model.assert_called_once_with("model.fmu", instance_name="controller", simulation=simulation)


def test_decorator_default_step_size():
    seen = []

    @fmpy_cosim("model.fmu", end_time=0.001)
    def step(sim, t, dt):
        seen.append((t, dt))

    def open_model(path, *, simulation, instance_name):
        return Counter(simulation)

    with patch("dse.fmpy.fmpy_model.FmpyModel", side_effect=open_model):
        run(step)
    assert seen == [(0.0, 0.0005), (0.0005, 0.0005)]


def test_decorator_runs_and_closes_model():
    seen = []
    models = []

    def open_model(path, *, simulation, instance_name):
        model = Counter(simulation)
        models.append(model)
        return model

    @fmpy_cosim("model.fmu", end_time=1.0, step_size=0.25)
    def step(sim, t, dt):
        """Step doc."""
        seen.append((t, dt))

    with patch("dse.fmpy.fmpy_model.FmpyModel", side_effect=open_model) as factory:
        run(step)
    factory.assert_called_once_with("model.fmu", instance_name=None, simulation=models[0].sim)
    assert models[0].sim.step_size == 0.25
    assert (step.__name__, step.__doc__) == ("step", "Step doc.")
    assert step.__module__ == __name__
    assert seen == [(0.0, 0.25), (0.25, 0.25), (0.5, 0.25), (0.75, 0.25)]
    assert models[0].closed


def test_decorator_closes_on_step_error():
    models = []

    def open_model(path, *, simulation, instance_name):
        model = Counter(simulation)
        models.append(model)
        return model

    @fmpy_cosim("model.fmu", end_time=1.0, step_size=0.25)
    def step(sim, t, dt):
        raise RuntimeError("boom")

    with (
        patch("dse.fmpy.fmpy_model.FmpyModel", side_effect=open_model),
        pytest.raises(RuntimeError, match="boom"),
    ):
        run(step)
    assert models[0].closed


def test_decorator_forwards_instance_name():
    @fmpy_cosim("model.fmu", end_time=0.0, instance_name="controller")
    def step(sim, t, dt):
        pass

    def open_model(path, *, simulation, instance_name):
        return Counter(simulation)

    with patch("dse.fmpy.fmpy_model.FmpyModel", side_effect=open_model) as factory:
        run(step)
    assert factory.call_args.args == ("model.fmu",)
    assert factory.call_args.kwargs["instance_name"] == "controller"
