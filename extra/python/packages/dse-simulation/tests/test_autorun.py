# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Script entrypoints run directly, but not when imported."""

import runpy

import pytest

from dse.simulation import run


def test_run_returns_result_and_executes_once():
    calls = []

    def runner():
        calls.append("run")
        return 42

    assert run(runner) == 42
    assert calls == ["run"]


def test_run_propagates_errors():
    def runner():
        raise RuntimeError("simulation failed")

    with pytest.raises(RuntimeError, match="simulation failed"):
        run(runner)


@pytest.mark.parametrize("module_name", ["__main__", "example"])
def test_autorun_execution_and_identity(tmp_path, module_name):
    script = tmp_path / "example.py"
    script.write_text(
        "from dse.simulation import autorun\n"
        "calls = []\n"
        "def runner():\n"
        "    calls.append('run')\n"
        "    return 42\n"
        "original = runner\n"
        "runner = autorun(runner)\n"
    )
    namespace = runpy.run_path(str(script), run_name=module_name)
    assert namespace["runner"] is namespace["original"]
    assert namespace["calls"] == (["run"] if module_name == "__main__" else [])
    assert namespace["runner"]() == 42


def test_autorun_propagates_errors(tmp_path):
    script = tmp_path / "example.py"
    script.write_text(
        "from dse.simulation import autorun\n"
        "@autorun\n"
        "def runner():\n"
        "    raise RuntimeError('simulation failed')\n"
    )
    with pytest.raises(RuntimeError, match="simulation failed"):
        runpy.run_path(str(script), run_name="__main__")
