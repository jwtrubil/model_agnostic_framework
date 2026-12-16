"""Geofabric stage: subset MERIT-Basins upstream of the basin outlet.

Ported from the former `1-geofabric/pre-process-geospatial-fabric.ipynb`.
Runs in the foreground (on a login or interactive node) before any job is
submitted, because datatool and gistool read the shapefile at submission.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .config import MERIT_COLUMNS, Config

log = logging.getLogger("pipeline")


def merit_files(cfg: Config) -> dict[str, list[Path]]:
    """Catchment, river and coastal-hillslope shapefiles for the configured layers."""
    root = Path(cfg.data["merit_basins"])
    version = root.name  # e.g. MERIT_Hydro_v07_Basins_v01_bugfix1
    layers = [int(n) for n in cfg.basin["merit_pfaf"]]
    return {
        "cat": [root / "pfaf_level_02" / f"cat_pfaf_{n}_{version}.shp" for n in layers],
        "riv": [root / "pfaf_level_02" / f"riv_pfaf_{n}_{version}.shp" for n in layers],
        "nca": [root / "coastal_hillslopes" / f"hillslope_{n}_clean.shp" for n in layers],
    }


def find_outlet_id(catchments, lat: float, lon: float, id_col: str) -> int:
    """ID of the catchment containing the outlet point (lon/lat, EPSG:4326)."""
    from shapely.geometry import Point

    hits = catchments[catchments.intersects(Point(lon, lat))]
    if len(hits) == 0:
        raise ValueError(
            f"no catchment contains the outlet (lat {lat}, lon {lon}). Check the "
            "coordinates (lat/lon order, sign of the longitude) and basin.merit_pfaf."
        )
    if len(hits) > 1:
        ids = ", ".join(str(i) for i in hits[id_col])
        raise ValueError(
            f"the outlet (lat {lat}, lon {lon}) lies on the boundary of several "
            f"catchments ({ids}); move it slightly onto the river."
        )
    return int(hits[id_col].iloc[0])


def extract(cfg: Config, force: bool = False, dry_run: bool = False) -> None:
    if cfg.uses_existing_geofabric:
        log.info("geofabric: using existing %s and %s", cfg.subbasins, cfg.rivers)
        return

    outputs = (cfg.subbasins, cfg.rivers, cfg.boundary)
    if all(p.is_file() for p in outputs) and not force:
        log.info("geofabric: already extracted in %s (use --force to redo)", cfg.dirs["geofabric"])
        return

    files = merit_files(cfg)
    if dry_run:
        log.info(
            "geofabric: would extract layer(s) %s upstream of lat %s, lon %s into %s",
            cfg.basin["merit_pfaf"],
            cfg.basin["outlet"]["lat"],
            cfg.basin["outlet"]["lon"],
            cfg.dirs["geofabric"],
        )
        return

    missing = [str(p) for group in files.values() for p in group if not p.is_file()]
    if missing:
        raise FileNotFoundError("MERIT-Basins file(s) not found:\n  " + "\n  ".join(missing))

    import geopandas as gpd
    import hydrant.topology.geom as gm
    import pandas as pd

    log.info("geofabric: reading MERIT-Basins layer(s) %s", cfg.basin["merit_pfaf"])
    cat, riv, nca = (
        pd.concat([gpd.read_file(p) for p in files[key]], ignore_index=True)
        for key in ("cat", "riv", "nca")
    )
    # MERIT-Basins files carry no CRS information; they are WGS84.
    for layer in (cat, riv, nca):
        layer.set_crs(epsg=4326, inplace=True, allow_override=True)

    c = MERIT_COLUMNS
    catchments = gm.prepare_cat(
        cat=cat,
        cat_col_id=c["id"],
        cst=nca,
        cst_col_mapper={"FID": c["id"]},
        cst_col_id=c["id"],
    )
    rivers = gm.prepare_riv(
        riv=riv,
        riv_cols={
            "id": c["id"],
            "next_id": c["downstream_id"],
            "slope": c["slope"],
            "length": c["length"],
            "length_direct": "lengthdir",
        },
        cat=catchments,
        cat_cols={"id": c["id"], "hillslope": "hillslope", "geom": "geometry"},
    )

    outlet = cfg.basin["outlet"]
    outlet_id = find_outlet_id(catchments, float(outlet["lat"]), float(outlet["lon"]), c["id"])
    log.info("geofabric: outlet catchment %s = %s", c["id"], outlet_id)

    sub_cat, sub_riv = gm.intersect_topology(
        cat=catchments,
        cat_cols={"id": c["id"]},
        riv=rivers,
        riv_cols={"id": c["id"], "next_id": c["downstream_id"]},
        outlet_id=[outlet_id],
    )

    cfg.dirs["geofabric"].mkdir(parents=True, exist_ok=True)
    sub_cat.to_file(cfg.subbasins)
    sub_riv.to_file(cfg.rivers)
    boundary = sub_cat[["geometry"]].dissolve()
    boundary["name"] = cfg.name
    boundary.to_file(cfg.boundary)
    log.info(
        "geofabric: %d subbasins, %d river segments written to %s",
        len(sub_cat),
        len(sub_riv),
        cfg.dirs["geofabric"],
    )
