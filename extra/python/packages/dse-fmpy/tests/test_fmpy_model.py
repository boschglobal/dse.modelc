# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""FMI lifecycle and cleanup contracts."""

from types import SimpleNamespace
from unittest.mock import MagicMock, call
from uuid import UUID

import pytest

from dse.fmpy.fmpy_model import FmpyModel
from dse.simulation import Simulation


@pytest.fixture
def fmu_setup(tmp_path, monkeypatch):
    directory = tmp_path / "extracted"
    directory.mkdir()
    fmu = MagicMock()
    description = SimpleNamespace(
        coSimulation=SimpleNamespace(modelIdentifier="model"),
        guid="guid",
        modelVariables=[],
    )
    monkeypatch.setattr("dse.fmpy.fmpy_model.extract", lambda path: str(directory))
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", lambda path: description)
    monkeypatch.setattr("dse.fmpy.fmpy_model._read_annotations", lambda path: {})
    monkeypatch.setattr("dse.fmpy.fmpy_model.FMU2Slave", lambda **kwargs: fmu)
    return directory, fmu


@pytest.mark.parametrize("step_size", [None, 0.025])
def test_model_step_size_default_and_override(fmu_setup, step_size):
    _, fmu = fmu_setup
    model = (
        FmpyModel("model.fmu") if step_size is None else FmpyModel("model.fmu", step_size=step_size)
    )
    expected = 0.0005 if step_size is None else step_size
    assert model.sim.step_size == expected
    model.step()
    fmu.doStep.assert_called_once_with(
        currentCommunicationPoint=0.0, communicationStepSize=expected
    )
    assert model.sim.time == expected
    model.close()


def test_supplied_simulation_controls_step_size(fmu_setup):
    _, fmu = fmu_setup
    simulation = Simulation(step_size=0.1)
    model = FmpyModel("model.fmu", step_size=0.025, simulation=simulation)
    model.step()
    assert model.sim is simulation
    fmu.doStep.assert_called_once_with(currentCommunicationPoint=0.0, communicationStepSize=0.1)
    model.close()


def test_generated_instance_names_are_distinct(fmu_setup, monkeypatch):
    _, fmu = fmu_setup
    factory = MagicMock(return_value=fmu)
    monkeypatch.setattr("dse.fmpy.fmpy_model.FMU2Slave", factory)

    first = FmpyModel("model.fmu")
    second = FmpyModel("model.fmu")
    names = [entry.kwargs["instanceName"] for entry in factory.call_args_list]
    assert len(set(names)) == 2
    for name in names:
        assert name.startswith("fmu-")
        assert UUID(hex=name.removeprefix("fmu-")).version == 4
    first.close()
    second.close()


@pytest.mark.parametrize("name", ["controller", ""])
def test_explicit_instance_name_is_forwarded(fmu_setup, monkeypatch, name):
    _, fmu = fmu_setup
    factory = MagicMock(return_value=fmu)
    monkeypatch.setattr("dse.fmpy.fmpy_model.FMU2Slave", factory)

    model = FmpyModel("model.fmu", instance_name=name)
    assert factory.call_args.kwargs["instanceName"] == name
    model.close()


@pytest.mark.parametrize(
    ("failure", "instantiated"),
    [
        ("instantiate", False),
        ("setupExperiment", True),
        ("enterInitializationMode", True),
        ("exitInitializationMode", True),
    ],
)
def test_initialization_failure_releases_only_valid_resources(fmu_setup, failure, instantiated):
    directory, fmu = fmu_setup
    error = RuntimeError(f"{failure} failed")
    getattr(fmu, failure).side_effect = error

    with pytest.raises(RuntimeError) as raised:
        FmpyModel("model.fmu")

    assert raised.value is error
    fmu.terminate.assert_not_called()
    assert fmu.freeInstance.call_count == int(instantiated)
    assert fmu.freeLibrary.call_count == int(not instantiated)
    assert not directory.exists()


def test_constructor_failure_removes_extraction_directory(fmu_setup, monkeypatch):
    directory, _ = fmu_setup
    error = RuntimeError("model description failed")
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", MagicMock(side_effect=error))

    with pytest.raises(RuntimeError) as raised:
        FmpyModel("model.fmu")
    assert raised.value is error
    assert not directory.exists()


def test_close_terminates_and_frees_once(fmu_setup):
    directory, fmu = fmu_setup
    model = FmpyModel("model.fmu")

    model.close()
    model.close()

    assert fmu.method_calls == [
        call.instantiate(),
        call.setupExperiment(startTime=0.0),
        call.enterInitializationMode(),
        call.exitInitializationMode(),
        call.terminate(),
        call.freeInstance(),
    ]
    assert not directory.exists()


def test_signal_access_before_and_after_close(fmu_setup, monkeypatch):
    _, fmu = fmu_setup
    variable = SimpleNamespace(valueReference=1, type="Real", name="counter", causality="output")
    description = SimpleNamespace(
        coSimulation=SimpleNamespace(modelIdentifier="model"),
        guid="guid",
        modelVariables=[variable],
    )
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", lambda path: description)
    fmu.getReal.return_value = [42.0]
    model = FmpyModel("model.fmu")
    signal = model.sim.signal["counter"]

    assert signal.value == 42.0
    signal.value = 43.0
    fmu.getReal.assert_called_once_with([1])
    fmu.setReal.assert_called_once_with([1], [43.0])

    model.close()
    with pytest.raises(RuntimeError, match="FMU is closed"):
        _ = signal.value
    with pytest.raises(RuntimeError, match="FMU is closed"):
        signal.value = 44.0
    fmu.getReal.assert_called_once_with([1])
    fmu.setReal.assert_called_once_with([1], [43.0])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(b"caf\xc3\xa9", "caf\u00e9"), ("caf\u00e9", "caf\u00e9"), (b"", ""), ("", ""), (None, "")],
)
def test_string_signal_read(fmu_setup, monkeypatch, raw, expected):
    _, fmu = fmu_setup
    variable = SimpleNamespace(valueReference=1, type="String", name="text", causality="input")
    description = SimpleNamespace(
        coSimulation=SimpleNamespace(modelIdentifier="model"),
        guid="guid",
        modelVariables=[variable],
    )
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", lambda path: description)
    fmu.getString.return_value = [raw]
    with FmpyModel("model.fmu") as model:
        assert model.sim.signal["text"].value == expected
        fmu.setString.assert_not_called()


def test_string_signal_invalid_utf8(fmu_setup, monkeypatch):
    _, fmu = fmu_setup
    variable = SimpleNamespace(valueReference=1, type="String", name="text", causality="input")
    description = SimpleNamespace(
        coSimulation=SimpleNamespace(modelIdentifier="model"),
        guid="guid",
        modelVariables=[variable],
    )
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", lambda path: description)
    fmu.getString.return_value = [b"\xff"]
    with FmpyModel("model.fmu") as model:
        with pytest.raises(UnicodeDecodeError):
            _ = model.sim.signal["text"].value


@pytest.mark.parametrize("value", ["", "caf\u00e9"])
def test_string_signal_write(fmu_setup, monkeypatch, value):
    _, fmu = fmu_setup
    variable = SimpleNamespace(valueReference=1, type="String", name="text", causality="input")
    description = SimpleNamespace(
        coSimulation=SimpleNamespace(modelIdentifier="model"),
        guid="guid",
        modelVariables=[variable],
    )
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", lambda path: description)
    with FmpyModel("model.fmu") as model:
        model.sim.signal["text"].value = value
        fmu.setString.assert_called_once_with([1], [value])


def test_string_signal_rejects_none(fmu_setup, monkeypatch):
    _, fmu = fmu_setup
    variable = SimpleNamespace(valueReference=1, type="String", name="text", causality="input")
    description = SimpleNamespace(
        coSimulation=SimpleNamespace(modelIdentifier="model"),
        guid="guid",
        modelVariables=[variable],
    )
    monkeypatch.setattr("dse.fmpy.fmpy_model.read_model_description", lambda path: description)
    with FmpyModel("model.fmu") as model:
        with pytest.raises(TypeError, match="does not accept None"):
            model.sim.signal["text"].value = None
        fmu.setString.assert_not_called()


@pytest.mark.parametrize("failure", ["terminate", "freeInstance"])
def test_close_failure_still_attempts_other_cleanup(fmu_setup, failure):
    directory, fmu = fmu_setup
    model = FmpyModel("model.fmu")
    error = RuntimeError(f"{failure} failed")
    getattr(fmu, failure).side_effect = error

    with pytest.raises(RuntimeError) as raised:
        model.close()
    assert raised.value is error
    fmu.terminate.assert_called_once_with()
    fmu.freeInstance.assert_called_once_with()
    assert not directory.exists()
    model.close()
    fmu.terminate.assert_called_once_with()
    fmu.freeInstance.assert_called_once_with()


def test_initialization_error_preserved_if_cleanup_also_fails(fmu_setup):
    directory, fmu = fmu_setup
    error = RuntimeError("setup failed")
    fmu.setupExperiment.side_effect = error
    fmu.freeInstance.side_effect = ValueError("free failed")

    with pytest.raises(RuntimeError) as raised:
        FmpyModel("model.fmu")
    assert raised.value is error
    assert any("ValueError: free failed" in note for note in error.__notes__)
    fmu.terminate.assert_not_called()
    fmu.freeInstance.assert_called_once_with()
    assert not directory.exists()


def test_close_can_retry_directory_cleanup(fmu_setup, monkeypatch):
    directory, fmu = fmu_setup
    model = FmpyModel("model.fmu")
    from dse.fmpy import fmpy_model

    remove = fmpy_model.shutil.rmtree
    monkeypatch.setattr(fmpy_model.shutil, "rmtree", MagicMock(side_effect=OSError("busy")))
    with pytest.raises(OSError, match="busy"):
        model.close()
    assert directory.exists()

    monkeypatch.setattr(fmpy_model.shutil, "rmtree", remove)
    model.close()
    assert not directory.exists()
    fmu.terminate.assert_called_once_with()
    fmu.freeInstance.assert_called_once_with()
