<!--
Copyright 2026 Robert Bosch GmbH

SPDX-License-Identifier: Apache-2.0
-->

# DSE Python Package - Simulation

Python 3.12+ simulator-independent simulation support for the Dynamic
Simulation Environment (DSE). The `dse.simulation` module provides signals,
models and simulation runners.

```sh
python -m pip install boschglobal-dse-simulation
```

## Usage

```python
from dse.simulation import Signal, Simulation


class Counter:  # a Model: sim, step(), close()
    def __init__(self, sim):
        self.sim, self.count = sim, 0
        sim.signal["count"] = Signal("count", lambda: self.count)

    def step(self):
        self.count += 1
        self.sim.time += self.sim.step_size

    def close(self):
        pass


def do_step(sim, t, dt):
    print(f"t={t:.3f} count={sim.signal['count'].value}")


sim = Simulation(end_time=0.003, step_size=0.001)
sim.attach(Counter)
with sim.run(do_step):
    pass
```
