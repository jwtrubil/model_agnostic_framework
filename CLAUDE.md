# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A config-driven pipeline that takes a basin outlet and builds a ready-to-run **MESH** hydrological model setup on the **DRAC Fir HPC** cluster (SLURM, Lmod modules, data under `/project/rrg-alpie/data/...`). One YAML file per basin (`config/<basin>.yaml`) holds every basin-specific setting; `python run.py <config>` does the rest. Running MESH itself is out of scope so far. It replaced an earlier workshop tutorial (notebooks + a bash/jq orchestrator), which is still in git history on `main`. The design borrows from the same group's CWARHM workflow (one control file per domain, default paths derived from a root + domain name, `_workflow_log` provenance).

## Commands

There is no local Python on the Windows dev machine except through **uv** (Python 3.11 matches Fir):
```
uv run --no-project --python 3.11 --with pyyaml,pytest,geopandas,xarray,scipy pytest tests -q
uv run --no-project --python 3.11 --with pyyaml pytest tests/test_data_stage.py::test_second_run_reuses_everything
uv run --no-project --python 3.11 --with pyyaml python run.py config/bow-at-calgary.yaml --dry-run --no-check-paths
```
MESHFlow and hydrant are not on PyPI under those names (PyPI's `hydrant` is unrelated). To exercise them locally, add `--with "git+https://github.com/kasra-keshavarz/hydrant.git" --with "git+https://github.com/kasra-keshavarz/meshflow"`. On Fir: `python run.py config/<basin>.yaml [--dry-run] [--stages geofabric,data,mesh] [--local] [--force]`.

## Architecture (`pipeline/`)

- `config.py`: the single loader. It merges `DEFAULTS`, expands `$VARS` itself (an unset variable is an error), validates, and derives every path from `paths.output_root/<basin.name>/` (overridable per folder in `paths.overrides`). `cfg.prefix` (name with non-alphanumerics → `_`) is the tool file prefix. Other modules must take paths and dates from `Config`, never re-derive them.
- `run.py` (repo root): the CLI. Stages always run in order geofabric → data → model.
- `geofabric.py`: MERIT-Basins subset via `hydrant.topology.geom` (`prepare_cat`, `prepare_riv`, `intersect_topology`). It runs in the foreground because datatool/gistool read the shapefile at submission time. The extraction always writes MERIT column names, so `basin.columns` may only differ when a user supplies `basin.subbasins`/`rivers`.
- `agnostic.py`: the data stage. Each output is a **data product** (`gis:<key>`, `forcing`, `remap`) with a fingerprint (hash of the settings that determine it, including a content hash of the subbasins shapefile). `decide()` applies `data.reuse` (`auto|never|always`). Fingerprints and job IDs live in `_workflow_log/products.json`, and stale outputs inside the run dir are deleted before resubmitting. `remap` is forced whenever `forcing` is resubmitted. Completion checks: gistool → `<prefix>stats_*.csv`, datatool → any `*.nc*`, easymore → an `easymore/.done` marker touched by our job script.
- `slurm.py`: datatool/gistool submit themselves (`--submit-job --parsable`, cluster file `<tool repo>/etc/clusters/drac.json`). easymore and the model stage run inside **our own job scripts** (`job_script()`), which set `--account`, `module restore <collection>` and `source <venv>/bin/activate`, because SLURM jobs do not inherit modules (easymore's own `--submit-job` failed with exit 127 for that reason). `Submitter.runner` is injectable, and tests use `FakeSbatch`. Dependencies are `afterok`: easymore waits for datatool; the model job waits for gistool + easymore.
- `models/`: one module per model, registered in `models/__init__.py:MODELS`. Each provides `requirements(cfg) -> Requirements` (which gistool layers, the forcing preset, the remap target), `build(cfg)` and `main()` (the model job runs `python -m pipeline.models.<model> <config copy>`). The data stage builds its requests from `requirements()`, so a new model (e.g. SUMMA) can ask for other layers without touching `agnostic.py`.
- `presets.py`: CaSR v3.2 variable names/units, the NALCMS classes and the NALCMS → CLASS GRU mapping. Variable names exist only here.
- `provenance.py`: logging and the `_workflow_log/` contents (run log, config copy, manifest with git commit, `products.json`). It writes nothing in `--dry-run`.

## Gotchas

- **MESHFlow (verified against GitHub HEAD, same as Fir):** `forcing_to_units`, `forcing_units` and `ddb_min_values` are matched by *standard* names (`air_temperature`, `river_slope`, ...); other keys are silently dropped. `models/mesh.py` passes `forcing_units` and leaves `forcing_to_units`/`ddb_min_values` at MESHFlow's defaults. `hydrology_params`/`run_options` belong at the top level of `settings`, not inside `class_params`. MESHFlow writes absolute paths into `forcing_files_list.txt`; `relativize_forcing_list()` rewrites them to `forcings/<file>` so the setup can be copied off the cluster. MESHFlow's `MESH_input_streamflow.txt` is a fixed Bow-at-Banff example; `write_streamflow()` replaces it with `cfg.gauges`, each placed at the drainage-database lat/lon (in minutes) of the subbasin polygon containing it, and logs modelled upstream area (`GridArea` accumulated along `Next`→`Rank`; ranks increase downstream) against `area_km2`. `patch_run_options()` drops MESHFlow's `pad_outlets` from `SHDFILEFLAG` (in MESH 1.5.8 it makes an nc_subbasin outlet drain into itself and doubles its drainage area) and sets `STREAMFLOWOUTFLAG daily`. Tested locally with the SA_MESH 1.5.8 Windows exe (`../Mesh/SA_MESH_1.5.8/`), run from the setup folder.
- **Dates:** the forcing window is UTC; the default simulation period is the whole days inside it. MESHFlow autodetects the model time zone from the basin centroid unless `mesh.model_time_zone` is set.
- **Tool arguments** are passed as argv lists (no shell). `--cache=$SLURM_TMPDIR` is passed literally on purpose, so the tools' own job scripts expand it on the compute node.
- **Line endings:** `.gitattributes` forces LF on `*.sh *.py *.yaml *.json`. Files edited on Windows (`core.autocrlf=true`) and copied to Fir otherwise fail with a bare `: No such file or directory`.
- **Notebook kernels on Fir** don't inherit terminal modules. The fix (in README "Troubleshooting") is `module restore scimods` in `~/.bashrc` plus a Positron server restart.
