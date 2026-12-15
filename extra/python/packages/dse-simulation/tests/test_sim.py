# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""The simulation interface and the generic runner (no FMU)."""

import pytest

from dse.simulation import Signal, Simulation


@pytest.mark.parametrize("step_size", [None, 0.025])
def test_step_size_default_and_override(step_size):
    sim = Simulation() if step_size is None else Simulation(step_size=step_size)
    assert sim.step_size == (0.0005 if step_size is None else step_size)


def test_simulation_module_and_network_mapping():
    from dse.simulation.simulation import Simulation as SimulationClass

    simulation = Simulation()
    other = Simulation()
    assert SimulationClass is Simulation
    assert simulation.network == {}
    assert simulation.network is not other.network
    assert not hasattr(simulation, "net")


def test_signal_value_and_metadata():
    store = {"u": 1.0}
    u = Signal("u", lambda: store["u"], lambda v: store.update(u=v), causality="input")
    u.value = 2.5
    assert (u.value, store["u"]) == (2.5, 2.5)
    assert (u.causality, u.type, u.annotations) == ("input", "", {})


def test_missing_annotation_does_not_raise():
    s = Signal("s", lambda: "", annotations={"tool": {"a": "1"}})
    assert s.annotation("tool", "a") == "1"
    assert s.annotation("tool", "missing") is None
    assert s.annotation("other", "a", "default") == "default"


def test_read_only_signal():
    with pytest.raises(AttributeError, match="read-only"):
        Signal("y", lambda: 0.0).value = 1.0


@pytest.mark.parametrize("signal_type", ["String", "Real", ""])
def test_none_is_rejected_by_writable_signals(signal_type):
    values = []
    signal = Signal("test", lambda: "", values.append, type=signal_type)
    with pytest.raises(TypeError, match="does not accept None"):
        signal.value = None
    assert values == []


class Counter:
    """Model: output y = number of steps done."""

    def __init__(self, simulation):
        self.steps = 0
        self.sim = simulation
        self.sim.signal = {"y": Signal("y", lambda: self.steps)}
        self.closed = 0

    def step(self):
        self.steps += 1
        self.sim.time = self.steps * self.sim.step_size

    def close(self):
        self.closed += 1


def test_simulation_steps_and_closes():
    simulation = Simulation(end_time=1.0, step_size=0.25)
    model = Counter(simulation)
    simulation.attach(lambda sim: model)
    seen = []

    def do_step(sim, t, dt):
        assert sim is simulation
        seen.append((t, dt, sim.signal["y"].value))

    with simulation.run(do_step) as sim:
        assert sim is simulation
        assert model.closed == 0
    assert seen == [(0.0, 0.25, 0), (0.25, 0.25, 1), (0.5, 0.25, 2), (0.75, 0.25, 3)]
    assert model.closed == 1


@pytest.mark.parametrize(
    ("end_time", "step_size", "steps"),
    [
        (0.75, 0.5, 1),  # non-integral: no partial step
        (0.3, 0.1, 3),  # 0.1 + 0.1 + 0.1 > 0.3 in floating point
        (1.0, 0.001, 1000),
        (0.991, 1.0, 1),  # within the 1% tolerance
        (0.989, 1.0, 0),  # beyond the 1% tolerance
    ],
)
def test_simulation_step_count(end_time, step_size, steps):
    simulation = Simulation(end_time=end_time, step_size=step_size)
    step = Step()
    simulation.attach(Counter)
    with simulation.run(step) as sim:
        assert sim.signal["y"].value == steps
    assert len(step.seen) == steps


@pytest.mark.parametrize(
    ("end_time", "step_size"),
    [
        (1.0, 0.0),
        (1.0, -0.5),
        (1.0, float("nan")),
        (1.0, float("inf")),
        (-1.0, 0.5),
        (float("nan"), 0.5),
        (float("inf"), 0.5),
    ],
)
def test_simulation_rejects_invalid_times(end_time, step_size):
    simulation = Simulation(end_time=end_time, step_size=step_size)
    model = Counter(simulation)
    simulation.attach(lambda sim: model)
    with pytest.raises(ValueError), simulation.run(Step()):
        pass
    assert (model.steps, model.closed) == (0, 1)


def test_simulation_closes_on_step_error():
    simulation = Simulation(end_time=1.0, step_size=0.25)
    model = Counter(simulation)
    simulation.attach(lambda sim: model)

    def do_step(sim, t, dt):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        with simulation.run(do_step):
            pass
    assert model.closed == 1


class Step:
    """Step function that records its calls and whether it was closed."""

    def __init__(self):
        self.seen = []
        self.closed = False

    def __call__(self, sim, t, dt):
        self.seen.append(t)

    def close(self):
        self.closed = True


def test_simulation_gives_final_state_then_closes():
    simulation = Simulation(end_time=1.0, step_size=0.25)
    model, step = Counter(simulation), Step()
    simulation.attach(lambda sim: model)

    with simulation.run(step) as sim:
        assert sim is simulation
        assert (sim.time, sim.signal["y"].value) == (1.0, 4)
        assert (step.closed, model.closed) == (False, 0)  # still open in the block
    assert step.seen == [0.0, 0.25, 0.5, 0.75]
    assert (step.closed, model.closed) == (True, 1)


def test_simulation_closes_on_error_in_block():
    simulation = Simulation(end_time=1.0, step_size=0.25)
    model = Counter(simulation)
    simulation.attach(lambda sim: model)

    with pytest.raises(AssertionError), simulation.run(Step()):
        raise AssertionError
    assert model.closed == 1


def test_simulation_attach_twice_raises():
    simulation = Simulation(end_time=1.0)
    simulation.attach(Counter)
    with pytest.raises(RuntimeError, match="already attached"):
        simulation.attach(Counter)


def test_simulation_without_model_raises():
    with pytest.raises(RuntimeError, match="no model"), Simulation(end_time=1.0).run(Step()):
        pass


def test_nested_run_is_rejected_without_closing_active_model():
    simulation = Simulation(end_time=0.25, step_size=0.25)
    model = Counter(simulation)
    simulation.attach(lambda sim: model)
    with simulation.run(Step()):
        with pytest.raises(RuntimeError, match="already running"), simulation.run(Step()):
            pass
        assert model.closed == 0
    assert model.closed == 1


def test_run_can_retry_after_factory_failure():
    simulation = Simulation(end_time=0.25, step_size=0.25)
    attempts = 0

    def open_model(sim):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("open failed")
        return Counter(sim)

    simulation.attach(open_model)
    with pytest.raises(RuntimeError, match="open failed"), simulation.run(Step()):
        pass
    with simulation.run(Step()) as sim:
        assert sim.time == 0.25


def test_model_using_another_simulation_is_closed_and_rejected():
    simulation = Simulation(end_time=1.0)
    model = Counter(Simulation())
    simulation.attach(lambda sim: model)
    with pytest.raises(ValueError, match="attached Simulation instance"), simulation.run(Step()):
        pass
    assert model.closed == 1


def test_repeated_runs_start_at_zero_and_open_fresh_models():
    simulation = Simulation(end_time=0.5, step_size=0.25)
    models = []

    def open_model(sim):
        model = Counter(sim)
        models.append(model)
        return model

    simulation.attach(open_model)
    for _ in range(2):
        step = Step()
        with simulation.run(step) as sim:
            assert sim is simulation
            assert sim.signal["y"].value == 2
        assert step.seen == [0.0, 0.25]
    assert len(models) == 2
    assert all(model.closed == 1 for model in models)
