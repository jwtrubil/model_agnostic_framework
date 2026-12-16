"""Model-specific stages.

Each model module provides:

- ``requirements(cfg) -> Requirements``: what it needs from the data stage
- ``build(cfg) -> Path``: build the model setup from the data products
- ``main(argv)``: entry point for ``python -m pipeline.models.<name> <config>``
  (what the model SLURM job runs)
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType

from ..config import ConfigError

MODELS = {
    "mesh": "pipeline.models.mesh",
}


def get(name: str) -> ModuleType:
    if name not in MODELS:
        raise ConfigError(f"unknown model {name!r}; available: {', '.join(MODELS)}")
    return import_module(MODELS[name])
