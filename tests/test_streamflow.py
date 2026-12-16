import logging

import pytest

from pipeline.config import ConfigError, load
from pipeline.models import mesh

gpd = pytest.importorskip("geopandas")
xr = pytest.importorskip("xarray")
pytest.importorskip("scipy")  # netCDF writer for the synthetic drainage database
from shapely.geometry import box  # noqa: E402

# Three subbasins in a row, draining west to east: 1 -> 2 -> 3 (outlet).
IDS = [1, 2, 3]


def _setup(tmp_path, write_config, gauges=None):
    cat = gpd.GeoDataFrame(
        {"COMID": IDS},
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1), box(2, 0, 3, 1)],
        crs=4326,
    )
    shp = tmp_path / "cat.shp"
    cat.to_file(shp)
    extra = {"basin": {"subbasins": str(shp), "rivers": str(tmp_path / "riv.shp")}}
    if gauges is not None:
        extra["gauges"] = gauges
    cfg = load(write_config(extra))

    setup = tmp_path / "setup"
    setup.mkdir()
    xr.Dataset(
        {
            "Rank": ("subbasin", [1.0, 2.0, 3.0]),
            "Next": ("subbasin", [2.0, 3.0, 0.0]),
            "GridArea": ("subbasin", [100e6, 200e6, 300e6]),
        },
        coords={
            "subbasin": IDS,
            "lat": ("subbasin", [0.5, 0.5, 0.5]),
            "lon": ("subbasin", [0.5, 1.5, 2.5]),
        },
    ).to_netcdf(setup / mesh.DRAINAGE_DB)
    return cfg, setup


def _read(setup):
    return (setup / mesh.STREAMFLOW_FILE).read_text(encoding="utf-8").splitlines()


def test_upstream_area_and_outlet(tmp_path, write_config):
    _, setup = _setup(tmp_path, write_config)
    subbasins, outlet = mesh.read_drainage_database(setup / mesh.DRAINAGE_DB)
    assert outlet == 3
    assert [round(subbasins[i].upstream_km2) for i in IDS] == [100, 300, 600]


def test_gauges_written_at_subbasin_coordinates(tmp_path, write_config):
    gauges = [
        {"id": "OUT", "lat": 0.2, "lon": 2.9, "area_km2": 600},
        {"id": "UP", "lat": 0.7, "lon": 0.1},
    ]
    cfg, setup = _setup(tmp_path, write_config, gauges)
    mesh.write_streamflow(cfg, setup)
    lines = _read(setup)
    assert lines[1] == "2 0 0 24 1980 2 0"  # simulation starts 1980-01-02 00:00
    assert lines[2] == "30.0000 150.0000 OUT"
    assert lines[3] == "30.0000 30.0000 UP"
    assert lines[4:] == ["-1\t-1"] * 4  # 2nd to 5th January


def test_no_gauges_uses_outlet(tmp_path, write_config):
    cfg, setup = _setup(tmp_path, write_config)
    mesh.write_streamflow(cfg, setup)
    lines = _read(setup)
    assert lines[1].startswith("1 0 0 24")
    assert lines[2] == "30.0000 150.0000 test-basin"


def test_gauge_on_boundary_uses_published_area(tmp_path, write_config):
    cfg, setup = _setup(tmp_path, write_config, [{"id": "G", "lat": 0.5, "lon": 1.0, "area_km2": 110}])
    mesh.write_streamflow(cfg, setup)
    assert _read(setup)[2] == "30.0000 30.0000 G"  # subbasin 1 (100 km²), not 2 (300)


def test_area_mismatch_and_outside_gauge_warn(tmp_path, write_config, caplog):
    gauges = [
        {"id": "BAD", "lat": 0.5, "lon": 1.5, "area_km2": 1000},
        {"id": "AWAY", "lat": 5, "lon": 5},
    ]
    cfg, setup = _setup(tmp_path, write_config, gauges)
    with caplog.at_level(logging.WARNING, logger="pipeline"):
        mesh.write_streamflow(cfg, setup)
    assert "BAD" in caplog.text and "wrong subbasin" in caplog.text
    assert "AWAY" in caplog.text and "outside the basin" in caplog.text
    assert _read(setup)[1].startswith("1 0 0 24")  # only BAD is written


def test_gauge_config_validation(write_config):
    with pytest.raises(ConfigError, match="lat must be a number"):
        load(write_config({"gauges": [{"id": "A", "lon": 1}]}))
    with pytest.raises(ConfigError, match="listed twice"):
        load(write_config({"gauges": [{"id": "A", "lat": 1, "lon": 1}] * 2}))
    cfg = load(write_config({"gauges": [{"id": "08NJ158", "lat": "49.47", "lon": -117.46}]}))
    assert cfg.gauges == [{"id": "08NJ158", "lat": 49.47, "lon": -117.46}]
