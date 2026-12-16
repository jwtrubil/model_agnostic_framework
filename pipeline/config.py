"""Load and validate a basin configuration file and derive every path from it.

The YAML file is the only place a user edits. Everything else (output
folders, file prefix, simulation dates) is derived here, so that the other
modules never re-derive or hard-code basin-specific values.
"""

from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    """Raised for missing, malformed or inconsistent configuration."""


# Column names of the MERIT-Basins geofabric. The geofabric stage always
# writes these; they only need changing for a user-supplied geofabric.
MERIT_COLUMNS = {
    "id": "COMID",
    "downstream_id": "NextDownID",
    "slope": "slope",
    "length": "lengthkm",
    "order": "order",
}

DEFAULTS: dict[str, Any] = {
    "model": "mesh",
    "experiment": None,
    "basin": {
        "merit_pfaf": [],
        "subbasins": None,
        "rivers": None,
        "columns": dict(MERIT_COLUMNS),
    },
    "gauges": [],
    "period": {"simulation_start": None, "simulation_end": None},
    "paths": {"overrides": {}},
    "data": {
        "merit_basins": None,
        "landcover_year": 2015,
        "landcover_version": "v3",  # picks e.g. 2015v3 when gistool writes several releases
        "soil": None,
        "reuse": "auto",
    },
    "cluster": {
        "module_collection": "scimods",
        "easymore_job": {"cpus": 4, "mem": "16000M", "time": "16:00:00"},
        "model_job": {"cpus": 1, "mem": "16000M", "time": "02:00:00"},
    },
    "mesh": {
        "gru_dim": "NGRU",
        "measurement_heights": {
            "wind_speed": 20,
            "specific_humidity": 20,
            "air_temperature": 20,
            "roughness_length": 50,
        },
        "model_time_zone": None,
        "gru_classes": {},
        "author": "MAF pipeline",
        "location": "",
    },
}

REQUIRED = (
    "basin.name",
    "basin.outlet.lat",
    "basin.outlet.lon",
    "period.start",
    "period.end",
    "paths.output_root",
    "paths.datatool",
    "paths.gistool",
    "data.casr",
    "data.landsat",
    "cluster.account",
    "cluster.venv",
)

# Folders derived from `<output_root>/<basin.name>/`; each can be overridden
# in `paths.overrides`.
DERIVED_DIRS = ("geofabric", "datatool", "gistool", "easymore", "model", "log")

REUSE_MODES = ("auto", "never", "always")

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_UNEXPANDED = re.compile(r"\$\{?[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime
    simulation_start: datetime
    simulation_end: datetime


@dataclass
class Config:
    source: Path
    raw: dict[str, Any]
    period: Period
    dirs: dict[str, Path]

    # --- simple accessors -------------------------------------------------
    @property
    def model(self) -> str:
        return self.raw["model"]

    @property
    def experiment(self) -> str | None:
        return self.raw["experiment"]

    @property
    def name(self) -> str:
        return self.raw["basin"]["name"]

    @property
    def prefix(self) -> str:
        """File prefix for tool outputs, e.g. ``bow_at_calgary_``."""
        return re.sub(r"[^A-Za-z0-9]", "_", self.name) + "_"

    @property
    def basin(self) -> dict[str, Any]:
        return self.raw["basin"]

    @property
    def columns(self) -> dict[str, str]:
        return self.raw["basin"]["columns"]

    @property
    def data(self) -> dict[str, Any]:
        return self.raw["data"]

    @property
    def paths(self) -> dict[str, Any]:
        return self.raw["paths"]

    @property
    def cluster(self) -> dict[str, Any]:
        return self.raw["cluster"]

    @property
    def model_label(self) -> str:
        return f"{self.model}-{self.experiment}" if self.experiment else self.model

    @property
    def run_dir(self) -> Path:
        return Path(self.paths["output_root"]) / self.name

    # --- geofabric files ----------------------------------------------------
    @property
    def uses_existing_geofabric(self) -> bool:
        return bool(self.basin["subbasins"])

    @property
    def subbasins(self) -> Path:
        if self.basin["subbasins"]:
            return Path(self.basin["subbasins"])
        return self.dirs["geofabric"] / f"{self.prefix}subbasins.shp"

    @property
    def rivers(self) -> Path:
        if self.basin["rivers"]:
            return Path(self.basin["rivers"])
        return self.dirs["geofabric"] / f"{self.prefix}rivers.shp"

    @property
    def boundary(self) -> Path:
        return self.dirs["geofabric"] / f"{self.prefix}boundary.shp"

    @property
    def gauges(self) -> list[dict[str, Any]]:
        """Streamflow gauges; ``id``, ``lat``, ``lon`` and optional ``area_km2``."""
        return self.raw["gauges"]

    def model_settings(self) -> dict[str, Any]:
        """The config section named after the model (e.g. ``mesh:``)."""
        return self.raw.get(self.model) or {}


# --------------------------------------------------------------------------
def load(path: str | os.PathLike) -> Config:
    """Read a YAML config, fill defaults, expand variables and validate it."""
    source = Path(path).resolve()
    if not source.is_file():
        raise ConfigError(f"config file not found: {source}")
    with open(source, encoding="utf-8") as f:
        user = yaml.safe_load(f) or {}
    if not isinstance(user, dict):
        raise ConfigError(f"{source}: expected a mapping at the top level")

    raw = _merge(copy.deepcopy(DEFAULTS), user)
    raw = _expand(raw)
    _check_required(raw)
    _validate(raw)

    period = _period(raw["period"])
    run_dir = Path(raw["paths"]["output_root"]) / raw["basin"]["name"]
    model_label = (
        f"{raw['model']}-{raw['experiment']}" if raw["experiment"] else raw["model"]
    )
    dirs = {
        "geofabric": run_dir / "geofabric",
        "datatool": run_dir / "datatool",
        "gistool": run_dir / "gistool",
        "easymore": run_dir / "easymore",
        "model": run_dir / "models" / model_label,
        "log": run_dir / "_workflow_log",
    }
    overrides = raw["paths"]["overrides"] or {}
    unknown = set(overrides) - set(DERIVED_DIRS)
    if unknown:
        raise ConfigError(
            f"paths.overrides: unknown folder(s) {sorted(unknown)}; "
            f"allowed: {list(DERIVED_DIRS)}"
        )
    dirs.update({k: Path(v) for k, v in overrides.items()})

    return Config(source=source, raw=raw, period=period, dirs=dirs)


def check_paths(cfg: Config, stages: set[str]) -> None:
    """Raise ConfigError listing every input path that does not exist."""
    needed: dict[str, Path] = {}
    if "geofabric" in stages:
        if cfg.uses_existing_geofabric:
            needed["basin.subbasins"] = cfg.subbasins
            needed["basin.rivers"] = cfg.rivers
        else:
            needed["data.merit_basins"] = Path(cfg.data["merit_basins"])
    if "data" in stages:
        needed["paths.datatool (extract-dataset.sh)"] = (
            Path(cfg.paths["datatool"]) / "extract-dataset.sh"
        )
        needed["paths.gistool (extract-gis.sh)"] = (
            Path(cfg.paths["gistool"]) / "extract-gis.sh"
        )
        needed["data.casr"] = Path(cfg.data["casr"])
        needed["data.landsat"] = Path(cfg.data["landsat"])
    if stages & {"data", "model"}:
        needed["cluster.venv"] = Path(cfg.cluster["venv"]) / "bin" / "activate"

    missing = [f"  {key}: {p}" for key, p in needed.items() if not p.exists()]
    if missing:
        raise ConfigError(
            "these paths from the config do not exist "
            "(use --no-check-paths to skip this check):\n" + "\n".join(missing)
        )


# --------------------------------------------------------------------------
def _merge(base: dict, user: dict) -> dict:
    for key, value in user.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = _merge(base[key], value)
        else:
            base[key] = value
    return base


def _expand(value: Any, where: str = "") -> Any:
    """Expand ``$VAR``/``~`` in every string; unset variables are an error."""
    if isinstance(value, dict):
        return {k: _expand(v, f"{where}.{k}" if where else str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand(v, where) for v in value]
    if isinstance(value, str):
        expanded = os.path.expanduser(os.path.expandvars(value))
        leftover = _UNEXPANDED.search(expanded)
        if leftover:
            raise ConfigError(
                f"{where}: environment variable {leftover.group(0)} is not set"
            )
        return expanded
    return value


def _get(raw: dict, dotted: str) -> Any:
    node: Any = raw
    for part in dotted.split("."):
        if not isinstance(node, dict) or node.get(part) in (None, ""):
            return None
        node = node[part]
    return node


def _check_required(raw: dict) -> None:
    missing = [key for key in REQUIRED if _get(raw, key) is None]
    basin = raw["basin"]
    if not basin.get("subbasins"):
        if not basin.get("merit_pfaf"):
            missing.append("basin.merit_pfaf (or basin.subbasins)")
        if not raw["data"].get("merit_basins"):
            missing.append("data.merit_basins (or basin.subbasins)")
    if missing:
        raise ConfigError("missing required setting(s): " + ", ".join(missing))


def _validate(raw: dict) -> None:
    name = str(raw["basin"]["name"])
    if not _NAME.match(name):
        raise ConfigError(
            f"basin.name {name!r} may only contain letters, digits, '-' and '_'"
        )
    exp = raw["experiment"]
    if exp is not None and not _NAME.match(str(exp)):
        raise ConfigError(f"experiment {exp!r} may only contain letters, digits, '-' and '_'")

    if raw["data"]["reuse"] not in REUSE_MODES:
        raise ConfigError(f"data.reuse must be one of {REUSE_MODES}")

    basin = raw["basin"]
    if bool(basin["subbasins"]) != bool(basin["rivers"]):
        raise ConfigError("basin.subbasins and basin.rivers must be given together")
    if not basin["subbasins"] and basin["columns"] != MERIT_COLUMNS:
        raise ConfigError(
            "basin.columns can only be changed when using an existing geofabric "
            "(basin.subbasins/basin.rivers); the MERIT extraction always writes "
            f"{MERIT_COLUMNS}"
        )
    missing_cols = set(MERIT_COLUMNS) - set(basin["columns"])
    if missing_cols:
        raise ConfigError(f"basin.columns is missing {sorted(missing_cols)}")

    for key in ("lat", "lon"):
        try:
            float(basin["outlet"][key])
        except (TypeError, ValueError):
            raise ConfigError(f"basin.outlet.{key} must be a number") from None
    if not -90 <= float(basin["outlet"]["lat"]) <= 90:
        raise ConfigError("basin.outlet.lat must be between -90 and 90 (check lat/lon order)")

    gauges = raw["gauges"] or []
    if not isinstance(gauges, list):
        raise ConfigError("gauges must be a list of {id, lat, lon}")
    seen = set()
    for i, g in enumerate(gauges):
        if not isinstance(g, dict) or not g.get("id"):
            raise ConfigError(f"gauges[{i}] needs an id, e.g. {{id: 08NJ158, lat: 49.47, lon: -117.46}}")
        g["id"] = str(g["id"])
        for key in ("lat", "lon") + (("area_km2",) if g.get("area_km2") is not None else ()):
            try:
                g[key] = float(g[key])
            except (KeyError, TypeError, ValueError):
                raise ConfigError(f"gauges[{i}] ({g['id']}): {key} must be a number") from None
        if not -90 <= g["lat"] <= 90:
            raise ConfigError(f"gauges[{i}] ({g['id']}): lat must be between -90 and 90")
        if g["id"] in seen:
            raise ConfigError(f"gauge {g['id']} is listed twice")
        seen.add(g["id"])
    raw["gauges"] = gauges


def _as_datetime(value: Any, key: str) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime.combine(value, time())
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.strip())
        except ValueError:
            pass
    raise ConfigError(f"period.{key}: {value!r} is not a date/time like 1980-01-01T13:00:00")


def _period(section: dict) -> Period:
    start = _as_datetime(section["start"], "start")
    end = _as_datetime(section["end"], "end")
    if end <= start:
        raise ConfigError("period.end must be after period.start")

    if section.get("simulation_start"):
        sim_start = _as_datetime(section["simulation_start"], "simulation_start")
    else:  # first midnight inside the forcing window
        midnight = datetime.combine(start.date(), time())
        sim_start = midnight if midnight == start else midnight + timedelta(days=1)
    if section.get("simulation_end"):
        sim_end = _as_datetime(section["simulation_end"], "simulation_end")
    else:  # last midnight inside the forcing window
        sim_end = datetime.combine(end.date(), time())

    if sim_end <= sim_start:
        raise ConfigError(
            "the simulation period is empty: period.start/end must span at least "
            "one whole day, or set period.simulation_start/simulation_end"
        )
    if sim_start < start or sim_end > end:
        raise ConfigError(
            f"simulation period {sim_start} - {sim_end} must lie inside the "
            f"forcing period {start} - {end}"
        )
    return Period(start, end, sim_start, sim_end)
