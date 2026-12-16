"""MESH model setup with MESHFlow.

Ported from the former `3-specific/meshflow_bow-at-calgary.ipynb`.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
from dataclasses import dataclass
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
    patch_run_options(out)
    write_streamflow(cfg, out)
    log.info("mesh: done")
    return out


# --- streamflow gauges ------------------------------------------------------
STREAMFLOW_FILE = "MESH_input_streamflow.txt"
DRAINAGE_DB = "MESH_drainage_database.nc"
AREA_TOLERANCE = 0.2  # warn when modelled and published areas differ by more


@dataclass(frozen=True)
class Subbasin:
    id: int
    lat: float
    lon: float
    upstream_km2: float


@dataclass(frozen=True)
class GaugeSite:
    id: str
    subbasin: Subbasin
    area_km2: float | None = None


def read_drainage_database(path: Path) -> tuple[dict[int, Subbasin], int]:
    """Subbasins of a MESH drainage database (keyed by id) and the outlet id.

    The upstream area of each subbasin is accumulated from ``GridArea`` (m²)
    along ``Next`` → ``Rank``; MESH ranks always increase downstream, so one
    pass in rank order is enough.
    """
    import xarray as xr

    with xr.open_dataset(path) as ddb:
        dim = ddb["Rank"].dims[0]
        ids = [int(v) for v in ddb[dim].values]
        rank = [int(v) for v in ddb["Rank"].values]
        nxt = [int(v) for v in ddb["Next"].values]
        area = [float(v) / 1e6 for v in ddb["GridArea"].values]
        lat = [float(v) for v in ddb["lat"].values]
        lon = [float(v) for v in ddb["lon"].values]

    acc = dict(zip(rank, area))
    for r, n in sorted(zip(rank, nxt)):
        if n > 0:
            acc[n] += acc[r]
    subbasins = {
        i: Subbasin(i, la, lo, acc[r]) for i, la, lo, r in zip(ids, lat, lon, rank)
    }
    outlets = [i for i, n in zip(ids, nxt) if n <= 0]
    outlet = max(outlets, key=lambda i: subbasins[i].upstream_km2)
    return subbasins, outlet


def locate_gauges(cfg: Config, subbasins: dict[int, Subbasin]) -> list[GaugeSite]:
    """Map each configured gauge to the subbasin polygon that contains it.

    A gauge on a shared boundary touches several subbasins; the one whose
    upstream area is closest to the published area (or else the largest,
    i.e. the most downstream) is used.
    """
    import geopandas as gpd

    id_col = cfg.columns["id"]
    cat = gpd.read_file(cfg.subbasins)[[id_col, "geometry"]].to_crs(4326)
    sites = []
    for g in cfg.gauges:
        point = gpd.points_from_xy([g["lon"]], [g["lat"]], crs=4326)[0]
        hits = [int(v) for v in cat.loc[cat.intersects(point), id_col]]
        hits = [subbasins[h] for h in hits if h in subbasins]
        if not hits:
            log.warning(
                "mesh: gauge %s (%.4f, %.4f) is outside the basin; left out of %s",
                g["id"], g["lat"], g["lon"], STREAMFLOW_FILE,
            )
            continue
        published = g.get("area_km2")
        if published:
            best = min(hits, key=lambda s: abs(s.upstream_km2 - published))
        else:
            best = max(hits, key=lambda s: s.upstream_km2)
        sites.append(GaugeSite(g["id"], best, published))
    return sites


def check_gauges(sites: list[GaugeSite]) -> None:
    """Log modelled vs published drainage areas; warn on likely mis-snapping."""
    by_subbasin: dict[int, list[str]] = {}
    for s in sites:
        by_subbasin.setdefault(s.subbasin.id, []).append(s.id)
        modelled = s.subbasin.upstream_km2
        if s.area_km2:
            ratio = modelled / s.area_km2
            log.info(
                "mesh: gauge %s -> subbasin %d, upstream area %.0f km² (published %.0f km², ratio %.2f)",
                s.id, s.subbasin.id, modelled, s.area_km2, ratio,
            )
            if abs(ratio - 1) > AREA_TOLERANCE:
                log.warning(
                    "mesh: gauge %s: modelled upstream area differs from the published "
                    "one by %.0f%%; the gauge may sit in the wrong subbasin (check its "
                    "coordinates against the river network)",
                    s.id, 100 * (ratio - 1),
                )
        else:
            log.info(
                "mesh: gauge %s -> subbasin %d, upstream area %.0f km²",
                s.id, s.subbasin.id, modelled,
            )
    for sid, gauges in by_subbasin.items():
        if len(gauges) > 1:
            log.warning("mesh: gauges %s all map to subbasin %d", ", ".join(gauges), sid)


def streamflow_text(sites: list[GaugeSite], start: datetime, end: datetime, title: str) -> str:
    """``MESH_input_streamflow.txt`` with daily rows of -1 (no observations).

    Gauge locations are the subbasin coordinates from the drainage database,
    in minutes, so MESH places each gauge on exactly that subbasin.
    """
    days = (end.date() - start.date()).days + 1
    jday = start.timetuple().tm_yday
    lines = [
        f"# {title}",
        f"{len(sites)} 0 0 24 {start.year} {jday} {start.hour}",
    ]
    lines += [
        f"{s.subbasin.lat * 60:.4f} {s.subbasin.lon * 60:.4f} {s.id}" for s in sites
    ]
    row = "\t".join(["-1"] * len(sites))
    lines += [row] * days
    return "\n".join(lines) + "\n"


def write_streamflow(cfg: Config, setup_dir: Path) -> None:
    """Replace MESHFlow's example streamflow file with the configured gauges.

    Without ``gauges`` in the config the basin outlet is used, with the basin
    name as its station ID.
    """
    subbasins, outlet = read_drainage_database(setup_dir / DRAINAGE_DB)
    if cfg.gauges:
        sites = locate_gauges(cfg, subbasins)
    else:
        sites = []
        log.info("mesh: no gauges in the config; using the basin outlet")
    if not sites:
        sites = [GaugeSite(cfg.name, subbasins[outlet])]
    check_gauges(sites)
    text = streamflow_text(
        sites,
        cfg.period.simulation_start,
        cfg.period.simulation_end,
        f"{cfg.name}: no observations yet; replace -1 with daily flows (m3/s)",
    )
    with open(setup_dir / STREAMFLOW_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    log.info("mesh: wrote %s with %d gauge(s)", STREAMFLOW_FILE, len(sites))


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


RUN_OPTIONS = "MESH_input_run_options.ini"

# Flag values MESHFlow writes that MESH 1.5.8 needs changed.
RUN_OPTION_FIXES = {
    # `pad_outlets` should append a sink below the outlet, but for
    # nc_subbasin the padded array is never used and the re-routing step
    # makes the outlet drain into itself (Next = its own Rank), doubling
    # its drainage area. Without it the outlet is MESH's ordinary outlet.
    "SHDFILEFLAG": ("nc_subbasin pad_outlets", "nc_subbasin"),
    # Write MESH_output_streamflow.csv for the gauges in the streamflow file.
    "STREAMFLOWOUTFLAG": ("none", "daily"),
}


def patch_run_options(setup_dir: Path) -> None:
    """Apply ``RUN_OPTION_FIXES`` to MESHFlow's run options file."""
    path = setup_dir / RUN_OPTIONS
    if not path.is_file():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0] in RUN_OPTION_FIXES:
            old, new = RUN_OPTION_FIXES[parts[0]]
            if parts[1].strip() == old:
                lines[i] = f"{parts[0]:<22}{new}"
                log.info("mesh: %s: %s %s -> %s", RUN_OPTIONS, parts[0], old, new)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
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
