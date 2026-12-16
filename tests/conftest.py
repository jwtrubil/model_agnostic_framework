import copy
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

BASE = {
    "model": "mesh",
    "basin": {
        "name": "test-basin",
        "outlet": {"lat": 51.051, "lon": -114.089},
        "merit_pfaf": [71],
    },
    "period": {"start": "1980-01-01T13:00:00", "end": "1980-01-05T12:00:00"},
    "paths": {
        "output_root": "{tmp}/runs",
        "datatool": "{tmp}/tools/datatool",
        "gistool": "{tmp}/tools/gistool",
    },
    "data": {
        "merit_basins": "{tmp}/data/MERIT_Hydro_v07_Basins_v01_bugfix1",
        "casr": "{tmp}/data/casr",
        "landsat": "{tmp}/data/landsat",
    },
    "cluster": {"account": "def-test", "venv": "{tmp}/venv"},
}


def _fill(node, tmp):
    if isinstance(node, dict):
        return {k: _fill(v, tmp) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, tmp) for v in node]
    if isinstance(node, str):
        return node.replace("{tmp}", tmp)
    return node


def _merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


@pytest.fixture
def write_config(tmp_path):
    """Write a config with paths under tmp_path; returns its path."""

    def _write(extra=None, name="basin.yaml"):
        data = _merge(copy.deepcopy(BASE), extra or {})
        data = _fill(data, tmp_path.as_posix())
        path = tmp_path / name
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
        return path

    return _write


class FakeSbatch:
    """Stands in for subprocess: returns increasing job IDs and records calls."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        return f"{1000 + len(self.calls)}\n"
