import pytest

import run
from pipeline.config import load
from pipeline.models import mesh


def test_dry_run_writes_and_submits_nothing(write_config, tmp_path, capsys):
    path = write_config()
    assert run.main([str(path), "--dry-run", "--no-check-paths"]) == 0
    out = capsys.readouterr().out
    assert not (tmp_path / "runs").exists()
    assert "extract-dataset.sh" in out and "extract-gis.sh" in out
    assert "easymore cli" in out
    assert "python -m pipeline.models.mesh" in out
    assert "--dependency=afterok:DRYRUN" in out


def test_dry_run_reports_missing_inputs_without_no_check_paths(write_config, capsys):
    assert run.main([str(write_config()), "--dry-run"]) == 1
    assert "do not exist" in capsys.readouterr().out


def test_stage_names(write_config):
    assert run.parse_stages("mesh", "mesh") == ["model"]
    assert run.parse_stages("data,geofabric", "mesh") == ["geofabric", "data"]
    with pytest.raises(ValueError):
        run.parse_stages("remap", "mesh")


def test_model_stage_alone_needs_data(write_config, capsys):
    assert run.main([str(write_config()), "--stages", "mesh", "--no-check-paths"]) == 1
    assert "run the data stage first" in capsys.readouterr().out


def test_meshflow_config(write_config, tmp_path):
    cfg = load(write_config({"mesh": {"gru_classes": {14: "crops"}}}))
    conf = mesh.meshflow_config(cfg, tmp_path / "lc.csv")
    # MESHFlow matches units by the standard names used as forcing_vars keys
    assert set(conf["forcing_units"]) == set(conf["forcing_vars"])
    assert "forcing_to_units" not in conf  # MESHFlow's defaults are MESH's units
    assert conf["forcing_vars"]["air_temperature"] == "CaSR_v3.2_P_TT_09975"
    core = conf["settings"]["core"]
    assert core["forcing_start_date"] == "1980-01-01 13:00:00"
    assert core["simulation_start_date"] == "1980-01-02 00:00:00"
    assert core["simulation_end_date"] == "1980-01-05 00:00:00"
    assert "model_time_zone" not in core
    assert conf["settings"]["class_params"]["grus"][14] == {"class": "crops"}
    assert conf["settings"]["class_params"]["grus"][1] == {"class": "needleleaf"}
    assert conf["forcing_files"] == str(cfg.dirs["easymore"])
    assert conf["main_id"] == "COMID" and conf["ds_main_id"] == "NextDownID"


def test_landcover_csv_selection(write_config):
    cfg = load(write_config())
    folder = cfg.dirs["gistool"] / "landcover"
    folder.mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="found: none"):
        mesh.landcover_csv(cfg)
    (folder / f"{cfg.prefix}entire_stats_NA_NALCMS_landcover_2015v3_30m.csv").write_text("")
    target = folder / f"{cfg.prefix}stats_NA_NALCMS_landcover_2015v3_30m.csv"
    target.write_text("")
    assert mesh.landcover_csv(cfg) == target  # the "entire_stats" file is ignored

    # gistool can write several releases of one year (seen for the Kootenay)
    (folder / f"{cfg.prefix}stats_NA_NALCMS_landcover_2015v2_30m.csv").write_text("")
    assert mesh.landcover_csv(cfg) == target  # data.landcover_version defaults to v3


def test_landcover_version_choice(write_config):
    cfg = load(write_config({"data": {"landcover_version": "v2"}}))
    folder = cfg.dirs["gistool"] / "landcover"
    folder.mkdir(parents=True)
    for v in ("v2", "v3"):
        (folder / f"{cfg.prefix}stats_NA_NALCMS_landcover_2015{v}_30m.csv").write_text("")
    assert mesh.landcover_csv(cfg).name.endswith("2015v2_30m.csv")

    cfg = load(write_config({"data": {"landcover_version": "v9"}}))
    with pytest.raises(FileNotFoundError, match="landcover_version"):
        mesh.landcover_csv(cfg)


def test_forcing_list_made_relative(tmp_path):
    setup = tmp_path / "mesh"
    (setup / "forcings").mkdir(parents=True)
    for name in ("a_1980010112.nc", "a_1980010212.nc"):
        (setup / "forcings" / name).write_text("")
    (setup / mesh.FORCING_LIST).write_text(
        "/home/user/scratch/maf-runs/b/models/mesh/forcings/a_1980010112.nc\n"
        "C:\\Users\\x\\mesh\\forcings\\a_1980010212.nc\n"
        "/elsewhere/other.nc\n"
    )
    mesh.relativize_forcing_list(setup)
    assert (setup / mesh.FORCING_LIST).read_bytes() == (
        b"forcings/a_1980010112.nc\nforcings/a_1980010212.nc\n/elsewhere/other.nc\n"
    )


def test_build_refuses_without_remapped_forcing(write_config):
    cfg = load(write_config())
    with pytest.raises(FileNotFoundError, match="remapped forcing is not complete"):
        mesh.build(cfg)


def test_run_options_patched(tmp_path):
    ini = tmp_path / mesh.RUN_OPTIONS
    ini.write_text(
        "   42   # Number of control flags\n"
        "SHDFILEFLAG           nc_subbasin pad_outlets\n"
        "STREAMFLOWOUTFLAG     none\n"
        "RUNMODE               runrte\n",
        encoding="utf-8",
    )
    mesh.patch_run_options(tmp_path)
    lines = ini.read_text(encoding="utf-8").splitlines()
    assert lines[1].split() == ["SHDFILEFLAG", "nc_subbasin"]
    assert lines[2].split() == ["STREAMFLOWOUTFLAG", "daily"]
    assert lines[3] == "RUNMODE               runrte"
