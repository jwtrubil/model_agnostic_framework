import pytest

gpd = pytest.importorskip("geopandas")
from shapely.geometry import box  # noqa: E402

from pipeline.config import load  # noqa: E402
from pipeline.geofabric import find_outlet_id, merit_files  # noqa: E402


def _catchments():
    return gpd.GeoDataFrame(
        {"COMID": [71000001, 71000002]},
        geometry=[box(-115, 51, -114.5, 51.5), box(-114.5, 51, -114, 51.5)],
        crs="EPSG:4326",
    )


def test_find_outlet_id():
    assert find_outlet_id(_catchments(), lat=51.2, lon=-114.2, id_col="COMID") == 71000002


def test_outlet_outside_layer():
    with pytest.raises(ValueError, match="lat/lon order"):
        find_outlet_id(_catchments(), lat=-114.2, lon=51.2, id_col="COMID")


def test_outlet_on_shared_boundary():
    with pytest.raises(ValueError, match="several"):
        find_outlet_id(_catchments(), lat=51.2, lon=-114.5, id_col="COMID")


def test_merit_file_names(write_config):
    files = merit_files(load(write_config({"basin": {"merit_pfaf": [71, 72]}})))
    assert [p.name for p in files["cat"]] == [
        "cat_pfaf_71_MERIT_Hydro_v07_Basins_v01_bugfix1.shp",
        "cat_pfaf_72_MERIT_Hydro_v07_Basins_v01_bugfix1.shp",
    ]
    assert files["nca"][0].name == "hillslope_71_clean.shp"
    assert files["riv"][0].parent.name == "pfaf_level_02"
