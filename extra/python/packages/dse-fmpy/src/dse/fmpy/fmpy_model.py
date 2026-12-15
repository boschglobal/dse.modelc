# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""An FMI 2 co-simulation FMU loaded with FMPy, as a ``Model``.

Each FMU variable is a ``Signal``, with its annotations.
"""

import shutil
import traceback
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Self
from uuid import uuid4

from dse.simulation import Signal, Simulation, Value
from fmpy import extract, read_model_description
from fmpy.fmi2 import FMU2Slave

# FMPy accessor per FMI 2 type (enumerations are integers).
_ACCESSOR = {
    "Real": "Real",
    "Integer": "Integer",
    "Boolean": "Boolean",
    "String": "String",
    "Enumeration": "Integer",
}


def _read_annotations(xml_path: Path) -> dict[str, dict[str, dict[str, str]]]:
    """Variable name -> tool -> annotation name -> text (FMPy does not read them)."""
    result: dict[str, dict[str, dict[str, str]]] = {}
    for sv in ET.parse(xml_path).getroot().iterfind("ModelVariables/ScalarVariable"):
        tools = {
            tool.get("name", ""): {
                annotation.get("name", ""): (annotation.text or "").strip()
                for annotation in tool.iterfind("Annotation")
            }
            for tool in sv.iterfind("Annotations/Tool")
        }
        if tools:
            result[sv.get("name", "")] = tools
    return result


class FmpyModel:
    """Loads, instantiates and initialises an FMU; ``sim`` holds its variables."""

    def __init__(
        self,
        path: str | Path,
        step_size: float = 0.0005,
        instance_name: str | None = None,
        *,
        simulation: Simulation | None = None,
    ):
        self._steps = 0  # time is steps * step_size, so it does not drift
        self._fmu: FMU2Slave | None = None
        self._instantiated = False
        self._initialized = False
        self._dir = extract(str(path))  # unzip to a temp folder
        try:
            md = read_model_description(self._dir)
            if md.coSimulation is None:
                raise ValueError(f"{path}: the FMU does not support co-simulation")
            annotations = _read_annotations(Path(self._dir) / "modelDescription.xml")
            self._fmu = FMU2Slave(
                guid=md.guid,
                unzipDirectory=self._dir,
                modelIdentifier=md.coSimulation.modelIdentifier,
                instanceName=instance_name if instance_name is not None else f"fmu-{uuid4().hex}",
            )
            self.sim = simulation if simulation is not None else Simulation(step_size=step_size)
            self.sim.signal = {
                v.name: self._signal(v, annotations.get(v.name, {})) for v in md.modelVariables
            }
            self._fmu.instantiate()
            self._instantiated = True
            self._fmu.setupExperiment(startTime=0.0)
            self._fmu.enterInitializationMode()
            self._fmu.exitInitializationMode()
            self._initialized = True
        except BaseException as exc:
            try:
                self.close()
            except BaseException as cleanup_error:
                exc.add_note(
                    "FMU cleanup also failed:\n"
                    + "".join(traceback.format_exception(cleanup_error))
                )
            raise

    def _signal(self, variable, annotations) -> Signal:
        fmu, vr, accessor = self._fmu, [variable.valueReference], _ACCESSOR[variable.type]
        get_fn, set_fn = getattr(fmu, "get" + accessor), getattr(fmu, "set" + accessor)

        def get() -> Value:
            if self._fmu is None:
                raise RuntimeError("FMU is closed")
            value = get_fn(vr)[0]
            if variable.type == "String":
                if isinstance(value, bytes):  # depends on the FMPy version
                    value = value.decode("utf-8")
                return "" if value is None else value
            return value

        def set(value: Value) -> None:
            if self._fmu is None:
                raise RuntimeError("FMU is closed")
            set_fn(vr, [value])

        return Signal(
            variable.name,
            get,
            set,
            type=variable.type,
            causality=variable.causality or "local",
            annotations=annotations,
        )

    def step(self) -> None:
        assert self._fmu is not None, "FMU is closed"
        sim = self.sim
        self._fmu.doStep(currentCommunicationPoint=sim.time, communicationStepSize=sim.step_size)
        self._steps += 1
        sim.time = self._steps * sim.step_size

    def _release_fmu(self) -> None:
        if self._fmu is None:
            return

        try:
            if self._initialized:
                self._fmu.terminate()
        finally:
            # freeInstance also unloads the library; retrying it could double-free.
            try:
                if self._instantiated:
                    self._fmu.freeInstance()
                else:
                    self._fmu.freeLibrary()
            finally:
                self._fmu = None

    def close(self) -> None:
        try:
            self._release_fmu()
        finally:
            if Path(self._dir).exists():
                shutil.rmtree(self._dir)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
