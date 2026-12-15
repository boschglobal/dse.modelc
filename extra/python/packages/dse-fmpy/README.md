<!--
Copyright 2026 Robert Bosch GmbH

SPDX-License-Identifier: Apache-2.0
-->

# DSE Python Package - FMPy

Python 3.12+ FMI 2 co-simulation support for the Dynamic Simulation Environment
(DSE). The `dse.fmpy` module runs FMUs using
[FMPy](https://github.com/CATIA-Systems/FMPy) and `boschglobal-dse-simulation`.

```sh
python -m pip install boschglobal-dse-fmpy
```


## Usage

```python
from dse.fmpy import fmpy_cosim
from dse.simulation import autorun


@autorun
@fmpy_cosim("model.fmu", end_time=0.01, step_size=0.001)
def do_step(sim, t, dt):
    print(t, {name: s.value for name, s in sim.signal.items() if s.causality == "output"})
```
