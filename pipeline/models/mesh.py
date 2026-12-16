"""MESH model setup with MESHFlow.

Ported from the former `3-specific/meshflow_bow-at-calgary.ipynb`.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .. import presets
from ..agnostic import gis_dir, remap_done_marker
from ..config import Config, load
from ..provenance import setup_logging
from ..requirements import Requirements

log = logging.getLogger("pipeline")

DATE_FMT = "%Y-%m-%d %H:%M:%S"


def requirements(cfg: Config) -> Requirements:
    return Requirements(
        gis=(presets.LANDCOVER_FRACTIONS,),
        forcing=presets.CASR_V32,
        remap_target="subbasins",
    )


def landcover_csv(cfg: Config) -> Path:
    """The per-subbasin landcover fractions CSV written by gistool."""
    folder = gis_dir(cfg, presets.LANDCOVER_FRACTIONS)
    # `<prefix>stats_*.csv` excludes gistool's `<prefix>entire_stats_*` file
    matches = sorted(folder.glob(f"{cfg.prefix}stats_*.csv"))
    if len(matches) > 1:
        # Some years exist in several releases (e.g. NALCMS 2015v2 and
        # 2015v3); gistool writes one file for each.
        tag = f"_{cfg.data['landcover_year']}{cfg.data['landcover_version'] or ''}_"
        matches = [m for m in matches if tag in m.name] or matches
    if len(matches) != 1:
        found = ", ".join(m.name for m in matches) or "none"
        hint = (
            " Set data.landcover_version (e.g. v3) to choose one."
            if len(matches) > 1
            else ""
        )
        raise FileNotFoundError(
            f"expected exactly one {cfg.prefix}stats_*.csv in {folder}, found: {found}.{hint}"
        )
    return matches[0]


def _fmt(value: datetime) -> str:
    return value.strftime(DATE_FMT)


def meshflow_config(cfg: Config, landcover: Path) -> dict:
    """Keyword arguments for ``meshflow.MESHWorkflow``."""
    mesh = cfg.model_settings()
    forcing = presets.CASR_V32
    cols = cfg.columns

    gru_classes = dict(presets.NALCMS_TO_CLASS)
    gru_classes.update({int(k): v for k, v in (mesh.get("gru_classes") or {}).items()})

    core = {
        "forcing_files": "multiple",
        "forcing_start_date": _fmt(cfg.period.start),
        "simulation_start_date": _fmt(cfg.period.simulation_start),
        "simulation_end_date": _fmt(cfg.period.simulation_end),
        "forcing_time_zone": "UTC",
        "output_path": "results",
    }
    if mesh.get("model_time_zone"):
        core["model_time_zone"] = mesh["model_time_zone"]

    return {
        "riv": str(cfg.rivers),
        "cat": str(cfg.subbasins),
        "landcover": str(landcover),
        "forcing_files": str(cfg.dirs["easymore"]),
        "forcing_vars": dict(forcing.variables),
        "forcing_units": dict(forcing.units),
        # `forcing_to_units` (the units MESH reads) and `ddb_min_values` are
        # left to MESHFlow's defaults. Both are keyed by standard names
        # (e.g. "air_temperature", "river_slope"); entries keyed any other way
        # are silently ignored, which is how the old notebook's values got lost.
        "main_id": cols["id"],
        "ds_main_id": cols["downstream_id"],
        "landcover_classes": dict(presets.NALCMS_CLASSES),
        "ddb_vars": {
            "river_slope": cols["slope"],
            "river_length": cols["length"],
            "river_class": cols["order"],
        },
        "ddb_units": {
            "river_slope": "dimensionless",
            "river_length": "kilometer",
            "river_class": "dimensionless",
        },
        "settings": {
            "core": core,
            "class_params": {
                "measurement_heights": dict(mesh["measurement_heights"]),
                "copyright": {
                    "author": mesh.get("author", ""),
                    "location": mesh.get("location", ""),
                },
                "grus": {k: {"class": v} for k, v in sorted(gru_classes.items())},
            },
            "hydrology_params": {},
            "run_options": {},
        },
        "gru_dim": mesh["gru_dim"],
        "hru_dim": "subbasin",
        "outlet_value": -9999,
    }


def build(cfg: Config) -> Path:
    """Build the MESH setup in ``<run>/models/mesh[-<experiment>]/``."""
    if not remap_done_marker(cfg).is_file():
        raise FileNotFoundError(
            f"remapped forcing is not complete ({remap_done_marker(cfg)} missing); "
            "check the easymore job log in " + str(cfg.dirs["log"])
        )
    config = meshflow_config(cfg, landcover_csv(cfg))

    import meshflow

    out = cfg.dirs["model"]
    if out.exists():
        log.info("mesh: removing previous setup in %s", out)
        shutil.rmtree(out)
    out.mkdir(parents=True)

    log.info("mesh: building MESH setup in %s", out)
    workflow = meshflow.MESHWorkflow(**config)
    workflow.run(save_path=str(out))
    workflow.save(str(out))
    relativize_forcing_list(out)
    log.info("mesh: done")
    return out


FORCING_LIST = "forcing_files_list.txt"


def relativize_forcing_list(setup_dir: Path) -> None:
    """Make the forcing file list relative so the setup can be copied anywhere.

    MESHFlow writes absolute paths into ``forcing_files_list.txt`` (read by
    MESH through ``FORCINGLIST`` in the run options). MESH resolves relative
    paths from the folder it runs in, so ``forcings/<file>`` keeps the setup
    working after it is copied off the cluster.
    """
    listing = setup_dir / FORCING_LIST
    if not listing.is_file():
        return
    lines = []
    for line in listing.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry:
            continue
        name = entry.replace("\\", "/").rsplit("/", 1)[-1]
        if (setup_dir / "forcings" / name).is_file():
            lines.append(f"forcings/{name}")
        else:
            log.warning("mesh: %s lists %s, which is not in forcings/; left unchanged", FORCING_LIST, entry)
            lines.append(entry)
    with open(listing, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the MESH setup for a basin config.")
    parser.add_argument("config", type=Path)
    args = parser.parse_args(argv)
    setup_logging(None)
    build(load(args.config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
