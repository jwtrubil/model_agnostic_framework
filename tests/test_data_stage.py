from conftest import FakeSbatch

from pipeline import agnostic, slurm
from pipeline.config import load
from pipeline.models import mesh
from pipeline.provenance import RunLog
from pipeline.slurm import Submitter


# --- commands ---------------------------------------------------------------------
def test_datatool_command(write_config, tmp_path):
    cfg = load(write_config())
    run = tmp_path / "runs" / "test-basin"
    argv = agnostic.datatool_command(cfg, mesh.requirements(cfg).forcing)
    assert argv[0] == str(tmp_path / "tools" / "datatool" / "extract-dataset.sh")
    assert "--dataset=CaSRv3.2" in argv
    assert f"--output-dir={run / 'datatool'}" in argv
    assert "--start-date=1980-01-01T13:00:00" in argv
    assert "--end-date=1980-01-05T12:00:00" in argv
    assert f"--shape-file={cfg.subbasins}" in argv
    assert "--cache=$SLURM_TMPDIR" in argv  # left for the compute node to expand
    assert f"--cluster={tmp_path / 'tools' / 'datatool' / 'etc' / 'clusters' / 'drac.json'}" in argv
    assert argv[-2:] == ["--submit-job", "--parsable"]
    variables = next(a for a in argv if a.startswith("--variable="))
    assert "CaSR_v3.2_P_TT_09975" in variables and variables.count(",") == 6


def test_gistool_command(write_config, tmp_path):
    cfg = load(write_config())
    req = mesh.requirements(cfg).gis[0]
    argv = agnostic.gistool_command(cfg, req)
    assert "--dataset=landsat" in argv
    assert "--variable=land-cover" in argv
    assert "--start-date=2015" in argv and "--end-date=2015" in argv
    assert "--stat=frac,coords" in argv
    assert "--fid=COMID" in argv
    assert "--prefix=test_basin_" in argv
    assert f"--output-dir={tmp_path / 'runs' / 'test-basin' / 'gistool' / 'landcover'}" in argv
    assert "--include-na" in argv
    assert f"--cluster={tmp_path / 'tools' / 'gistool' / 'etc' / 'clusters' / 'drac.json'}" in argv


def test_easymore_folders_end_with_slash(write_config):
    # easymore exits with "the provided temporary folder ... should end with (/)"
    cfg = load(write_config())
    argv = agnostic.easymore_command(cfg, mesh.requirements(cfg).forcing)
    for flag in ("--cache=", "--output-dir="):
        value = next(a for a in argv if a.startswith(flag))
        assert value.endswith("/") and not value.endswith("//"), value


def test_easymore_job_script_sets_up_environment(write_config, tmp_path):
    cfg = load(write_config())
    script = agnostic.easymore_job_script(cfg, mesh.requirements(cfg).forcing)
    lines = script.splitlines()
    assert lines[0] == "#!/bin/bash"
    assert "#SBATCH --account=def-test" in lines
    assert "module restore scimods" in lines
    assert any(l.startswith("source ") and "/bin/activate" in l for l in lines)
    # every #SBATCH line comes before the first command
    first_cmd = next(i for i, l in enumerate(lines) if l.startswith("module"))
    assert all(i < first_cmd for i, l in enumerate(lines) if l.startswith("#SBATCH"))
    easymore = next(l for l in lines if l.startswith("easymore cli"))
    assert "'--source-nc=" in easymore and "**/*.nc*'" in easymore  # glob is quoted
    assert "--submit-job" not in easymore
    assert lines[-1].startswith("touch ") and lines[-1].rstrip("'").endswith(".done")
    assert lines.index("set -eo pipefail") < lines.index(easymore)


def test_parse_job_id():
    assert slurm.parse_job_id("12345\n") == "12345"
    assert slurm.parse_job_id("12345;fir\n") == "12345"
    assert slurm.parse_job_id("Submitting job...\nusing cluster file x\n777\n") == "777"
    try:
        slurm.parse_job_id("sbatch: error: something")
    except slurm.SubmissionError:
        pass
    else:
        raise AssertionError("expected SubmissionError")


# --- reuse ---------------------------------------------------------------------------
def _run_stage(cfg):
    fake = FakeSbatch()
    runlog = RunLog(cfg)
    jobs, decisions = agnostic.run_data_stage(
        cfg, mesh.requirements(cfg), Submitter(runner=fake), runlog
    )
    return jobs, {d.product.key: d for d in decisions}, fake


def _fake_outputs(cfg):
    """Create the files the real jobs would have produced."""
    lc = cfg.dirs["gistool"] / "landcover"
    lc.mkdir(parents=True, exist_ok=True)
    (lc / f"{cfg.prefix}stats_NA_NALCMS_landcover_2015v3_30m.csv").write_text("COMID\n")
    year = cfg.dirs["datatool"] / "1980"
    year.mkdir(parents=True, exist_ok=True)
    (year / f"{cfg.prefix}1980010112.nc").write_text("")
    cfg.dirs["easymore"].mkdir(parents=True, exist_ok=True)
    agnostic.remap_done_marker(cfg).write_text("")


def test_first_run_submits_everything_with_dependencies(write_config):
    cfg = load(write_config())
    jobs, decisions, fake = _run_stage(cfg)
    assert set(jobs) == {"gis:landcover", "forcing", "remap"}
    assert all(d.submit for d in decisions.values())
    sbatch = next(c for c in fake.calls if c[0] == "sbatch")
    assert f"--dependency=afterok:{jobs['forcing']}" in sbatch
    assert (cfg.dirs["log"] / "products.json").is_file()


def test_second_run_reuses_everything(write_config):
    cfg = load(write_config())
    _run_stage(cfg)
    _fake_outputs(cfg)
    jobs, decisions, fake = _run_stage(cfg)
    assert jobs == {} and fake.calls == []
    assert not any(d.submit for d in decisions.values())


def test_changed_period_resubmits_forcing_and_remap_only(write_config):
    path = write_config()
    cfg = load(path)
    _run_stage(cfg)
    _fake_outputs(cfg)
    cfg2 = load(write_config({"period": {"end": "1980-01-06T12:00:00"}}))
    jobs, decisions, _ = _run_stage(cfg2)
    assert set(jobs) == {"forcing", "remap"}
    assert "settings changed" in decisions["forcing"].reason
    assert "regenerated" in decisions["remap"].reason
    assert not decisions["gis:landcover"].submit
    # stale forcing files were cleared before resubmitting
    assert not any(cfg2.dirs["datatool"].rglob("*.nc*"))


def test_reuse_never_and_always(write_config):
    cfg = load(write_config())
    _run_stage(cfg)
    _fake_outputs(cfg)

    jobs, _, _ = _run_stage(load(write_config({"data": {"reuse": "never"}})))
    assert set(jobs) == {"gis:landcover", "forcing", "remap"}

    _fake_outputs(cfg)
    changed = load(write_config({"data": {"reuse": "always", "landcover_year": 2020}}))
    jobs, decisions, _ = _run_stage(changed)
    assert jobs == {}
    assert "always" in decisions["gis:landcover"].reason


def test_existing_outputs_without_record_are_regenerated(write_config):
    cfg = load(write_config())
    _fake_outputs(cfg)
    jobs, decisions, _ = _run_stage(cfg)
    assert set(jobs) == {"gis:landcover", "forcing", "remap"}
    assert "no record" in decisions["forcing"].reason


def test_missing_products(write_config):
    cfg = load(write_config())
    reqs = mesh.requirements(cfg)
    assert agnostic.missing_products(cfg, reqs) == ["gis:landcover", "remap"]
    _fake_outputs(cfg)
    assert agnostic.missing_products(cfg, reqs) == []
