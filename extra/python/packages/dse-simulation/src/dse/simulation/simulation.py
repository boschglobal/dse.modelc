# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Simulation, signals, and the model and network protocols.

A step function ``fn(sim, t, dt)`` uses ``sim.signal[name].value`` and the
networks in ``sim.network`` (added by decorators such as ``@ncodec``).
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from math import isfinite
from typing import Any, Protocol

Value = float | int | bool | str
Annotations = Mapping[str, Mapping[str, str]]  # tool -> name -> text


class Signal:
    """A signal: ``value`` and metadata (``type``, ``causality``, ``annotations``).

    Without ``set`` the signal is read-only.
    """

    def __init__(
        self,
        name: str,
        get: Callable[[], Value],
        set: Callable[[Value], None] | None = None,
        *,
        type: str = "",
        causality: str = "",
        annotations: Annotations | None = None,
    ):
        self.name = name
        self.type = type
        self.causality = causality
        self.annotations: Annotations = annotations or {}
        self._get = get
        self._set = set

    @property
    def value(self) -> Value:
        return self._get()

    @value.setter
    def value(self, value: Value) -> None:
        if self._set is None:
            raise AttributeError(f"signal {self.name!r} is read-only")
        if value is None:
            raise TypeError(f"signal {self.name!r} does not accept None")
        self._set(value)

    def annotation(self, tool: str, name: str, default: str | None = None) -> str | None:
        """One annotation value, or ``default``."""
        return self.annotations.get(tool, {}).get(name, default)

    def __repr__(self) -> str:
        return f"Signal({self.name!r}, type={self.type!r}, causality={self.causality!r})"


class Network(Protocol):
    """A bus network of a simulation (e.g. ``ncodec.Net``)."""

    def send(self, id: int, data: bytes, meta: Any = None) -> None:
        """Send a message in this step."""

    def recv(self) -> Iterator[Any]:
        """Yield the messages received in this step."""
        ...


class Simulation:
    """A simulation: signals, networks and one attached model.

    ``with sim.run(fn)`` runs the model, yields at the final state and closes
    the model when the block exits.
    """

    def __init__(
        self,
        signals: Iterable[Signal] = (),
        *,
        end_time: float = 0.0,
        step_size: float = 0.0005,
    ):
        self.signal: dict[str, Signal] = {s.name: s for s in signals}
        self.network: dict[str, Network] = {}  # filled by network decorators (@ncodec)
        self.end_time = end_time
        self.step_size = step_size
        self.time = 0.0  # start of the next step; advanced by the model
        self._open: Callable[[Simulation], Model] | None = None
        self._running = False

    def attach(self, model: Callable[["Simulation"], "Model"]) -> None:
        """Attach a model factory: ``model(sim)`` returns a ``Model``."""
        if self._open is not None:
            raise RuntimeError("a model is already attached")
        self._open = model

    def _steps(self) -> Iterator[None]:
        """Yield once for each full step that fits before ``end_time``.

        Same algorithm as ``model_runtime_step()`` in ModelC.
        """
        if not (isfinite(self.step_size) and self.step_size > 0):
            raise ValueError(f"step_size must be positive and finite: {self.step_size}")
        if not (isfinite(self.end_time) and self.end_time >= 0):
            raise ValueError(f"end_time must be non-negative and finite: {self.end_time}")

        epsilon = self.step_size * 0.01
        time = 0.0
        correction = 0.0
        while time + epsilon < self.end_time:
            # Increment via Kahan summation: stop_time = time + step_size.
            y = self.step_size - correction
            stop_time = time + y

            # Stop time past the simulation end time.
            if stop_time > self.end_time + epsilon:
                break

            # Step accepted, now commit the correction.
            correction = (stop_time - time) - y
            yield
            time = stop_time

    @contextmanager
    def run(self, fn: "StepFn") -> Iterator["Simulation"]:
        """Run the step function, yield the final state, then close resources."""
        if self._open is None:
            raise RuntimeError("no model attached")
        if self._running:
            raise RuntimeError("simulation is already running")
        self._running = True
        try:
            self.time = 0.0
            model = None
            try:
                model = self._open(self)
                if model.sim is not self:
                    raise ValueError("model must use the attached Simulation instance")
                for _ in self._steps():
                    fn(self, self.time, self.step_size)
                    model.step()
                yield self
            finally:
                try:
                    close = getattr(fn, "close", None)
                    if close is not None:
                        close()
                finally:
                    if model is not None:
                        model.close()
        finally:
            self._running = False


class Model(Protocol):
    """A simulator behind a ``Simulation`` (e.g. an FMU)."""

    sim: Simulation

    def step(self) -> None:
        """Advance from ``sim.time`` by ``sim.step_size`` (and update ``sim.time``)."""

    def close(self) -> None:
        """Release the simulator. Must be safe to call more than once."""


StepFn = Callable[[Simulation, float, float], None]
