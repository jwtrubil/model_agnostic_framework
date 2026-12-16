from datetime import datetime
from pathlib import Path

import pytest

from pipeline.config import ConfigError, check_paths, load


def test_defaults_and_derived_paths(write_config, tmp_path):
    cfg = load(write_config())
    run = tmp_path / "runs" / "test-basin"
    assert cfg.run_dir == run
    assert cfg.prefix == "test_basin_"
    assert cfg.dirs["datatool"] == run / "datatool"
    assert cfg.dirs["model"] == run / "models" / "mesh"
    assert cfg.dirs["log"] == run / "_workflow_log"
    assert cfg.subbasins == run / "geofabric" / "test_basin_subbasins.shp"
    assert cfg.columns["id"] == "COMID"
    assert cfg.data["reuse"] == "auto"
    assert cfg.cluster["module_collection"] == "scimods"


def test_experiment_changes_model_dir_only(write_config, tmp_path):
    cfg = load(write_config({"experiment": "test2"}))
    run = tmp_path / "runs" / "test-basin"
    assert cfg.dirs["model"] == run / "models" / "mesh-test2"
    assert cfg.dirs["easymore"] == run / "easymore"


def test_default_simulation_period_is_whole_days_inside_forcing(write_config):
    p = load(write_config()).period
    assert p.start == datetime(1980, 1, 1, 13)
    assert p.simulation_start == datetime(1980, 1, 2)
    assert p.simulation_end == datetime(1980, 1, 5)


def test_explicit_simulation_period_outside_forcing_is_rejected(write_config):
    path = write_config({"period": {"simulation_start": "1980-01-01 00:00:00"}})
    with pytest.raises(ConfigError, match="inside the forcing period"):
        load(path)


def test_end_before_start_is_rejected(write_config):
    with pytest.raises(ConfigError, match="after period.start"):
        load(write_config({"period": {"end": "1979-12-31T00:00:00"}}))


def test_environment_variables_are_expanded(write_config, monkeypatch, tmp_path):
    monkeypatch.setenv("MAF_TEST_ROOT", str(tmp_path / "elsewhere"))
    cfg = load(write_config({"paths": {"output_root": "$MAF_TEST_ROOT/runs"}}))
    assert cfg.run_dir == tmp_path / "elsewhere" / "runs" / "test-basin"


def test_unset_environment_variable_is_an_error(write_config, monkeypatch):
    monkeypatch.delenv("MAF_UNSET_VAR", raising=False)
    with pytest.raises(ConfigError, match=r"paths.output_root.*MAF_UNSET_VAR"):
        load(write_config({"paths": {"output_root": "$MAF_UNSET_VAR/runs"}}))


def test_missing_required_settings_are_listed(write_config):
    path = write_config({"cluster": {"account": None}, "data": {"casr": None}})
    with pytest.raises(ConfigError) as err:
        load(path)
    assert "cluster.account" in str(err.value) and "data.casr" in str(err.value)


def test_merit_settings_not_needed_with_existing_geofabric(write_config, tmp_path):
    cfg = load(
        write_config(
            {
                "basin": {
                    "merit_pfaf": [],
                    "subbasins": f"{tmp_path}/k_cat.shp",
                    "rivers": f"{tmp_path}/k_riv.shp",
                    "columns": {"id": "ID"},
                },
                "data": {"merit_basins": None},
            }
        )
    )
    assert cfg.uses_existing_geofabric
    assert cfg.subbasins == tmp_path / "k_cat.shp"
    assert cfg.columns["id"] == "ID"
    assert cfg.columns["downstream_id"] == "NextDownID"


def test_custom_columns_require_existing_geofabric(write_config):
    with pytest.raises(ConfigError, match="existing geofabric"):
        load(write_config({"basin": {"columns": {"id": "ID"}}}))


def test_bad_name_and_reuse_mode(write_config):
    with pytest.raises(ConfigError, match="basin.name"):
        load(write_config({"basin": {"name": "bow at calgary"}}))
    with pytest.raises(ConfigError, match="data.reuse"):
        load(write_config({"data": {"reuse": "sometimes"}}))


def test_overrides(write_config, tmp_path):
    cfg = load(write_config({"paths": {"overrides": {"gistool": f"{tmp_path}/gis"}}}))
    assert cfg.dirs["gistool"] == tmp_path / "gis"
    with pytest.raises(ConfigError, match="unknown folder"):
        load(write_config({"paths": {"overrides": {"gistoool": "x"}}}))


def test_check_paths_lists_every_missing_input(write_config):
    cfg = load(write_config())
    with pytest.raises(ConfigError) as err:
        check_paths(cfg, {"geofabric", "data", "model"})
    msg = str(err.value)
    for key in ("data.merit_basins", "extract-dataset.sh", "extract-gis.sh", "data.casr", "cluster.venv"):
        assert key in msg


def test_example_config_loads():
    cfg = load(Path(__file__).resolve().parent.parent / "config" / "bow-at-calgary.yaml")
    assert cfg.name == "bow-at-calgary"
    assert cfg.basin["merit_pfaf"] == [71]
