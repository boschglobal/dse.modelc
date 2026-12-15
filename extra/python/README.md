<!--
Copyright 2026 Robert Bosch GmbH

SPDX-License-Identifier: Apache-2.0
-->

# DSE Python Package

Python 3.12+ simulation support for the Dynamic Simulation Environment (DSE).

| Package | Module | Content |
| ------- | ------ | ------- |
| `boschglobal-dse` | | Meta-package installing simulation and FMPy |
| `boschglobal-dse-fmpy` | `dse.fmpy` | FMI 2 co-simulation FMUs using FMPy |
| `boschglobal-dse-simulation` | `dse.simulation` | Simulation, signals and runners |


```sh
python -m pip install boschglobal-dse
```


## Development

Requires Docker and Make. Run from `extra/python`:

```sh
# Build.
make build

# Run tests.
make test

# Lint and fix code.
make lint

# Remove build artifacts.
make clean
make cleanall
```

Run `make build` from the repository root before the e2e tests to build the
counter FMU. Run `make build` in `extra/python` to prepare the wheels.
