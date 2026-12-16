# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

Training material (not a software package) for the Model-Agnostic Framework (MAF): a walkthrough that sets up the **MESH** hydrological model for the **Bow River at Calgary** catchment. Participants run it on the **DRAC Fir HPC** cluster (SLURM, Lmod modules, data under `/project/rrg-alpie/data/...`). There is no build, lint or test suite. The "code" is Jupyter notebooks, one Bash/jq orchestrator, and config files. Nothing here can run on this Windows machine: the HPC data paths, SLURM and the external tools don't exist locally.

The `Training_slides_MAF_CONFLUENCE.{pdf,pptx}` files are the accompanying slide deck. Updates are usually made once a year for each workshop (see git log: "Updating for 2026...").

## Pipeline: the numbered directories are sequential steps

1. **`0-prerequisites/`**: `requirements_fir.txt` (pinned pip deps, including git installs of `easymore`, `hydrant` and `meshflow`). The root `README.md` gives the `module load ...` line for Fir and the venv/ipykernel setup (`$HOME/virtual-envs/scienv`, repo cloned to `$HOME/github-repos/maf`). Module order matters: see `CHANGELOG`. `scipy-stack`/`ipykernel` must stay late in the list, or venv `sys.path` breaks. Notebook kernels (JupyterLab, Positron) don't inherit modules loaded in a terminal. The fix is `module restore scimods` in `~/.bashrc` plus a full Positron server restart: see the README "Troubleshooting" section.
2. **`1-geofabric/`**: `pre-process-geospatial-fabric.ipynb` subsets MERIT-Basins (pfaf level 02, layer 71) with `hydrant.topology.geom` (`prepare_cat`, `prepare_riv`, `intersect_topology`) upstream of the outlet COMID `71027942` (gauge 51.051, -114.089). It writes `bow-at-calgary-geofabric/bcalgary_{subbasins,rivers}.shp` plus a dissolved boundary. These shapefiles are committed and feed every later step. The ID field is `COMID` and the downstream field is `NextDownID`.
3. **`2-agnostic/`**: model-agnostic data prep with three external tools, each cloned separately to `$HOME/github-repos/`:
   - `datatool` (`extract-dataset.sh`): subsets the CaSRv3.2 meteorological forcing.
   - `gistool` (`extract-gis.sh`): landcover and soil subsetting plus zonal stats per `COMID`.
   - `easymore cli`: remaps the datatool NetCDF output onto the sub-basins.
   `2-agnostic/README.md` also has the standalone commands for each tool.
4. **`3-specific/`**: `meshflow_bow-at-calgary.ipynb` builds the MESH instance with `meshflow.MESHWorkflow(**config)` → `.run()` → `.save()`. It reads the shapefiles from step 1 and the gistool and easymore outputs from `$HOME/scratch/bc-models/`. The `setting_files/` folder holds the MESH `.ini`/`.txt` templates. (`Untitled.ipynb` is a scratch notebook.)
5. **`4-outputs/`**: committed sample outputs from each stage (5 days in Jan 1980) and a complete `mesh-bow-at-calgary/` instance, so participants can follow along without running jobs.

## The agnostic orchestrator (`2-agnostic/model-agnostic.sh` + `.json`)

Run with `./model-agnostic.sh model-agnostic.json` (modules loaded and venv active). It logs to `2-agnostic/model-agnostic.log`.

The JSON must have exactly three top-level keys with matching sub-keys (`met`, `gis`, `remap`):
- `exec`: the command for each section.
- `args`: a list of argument objects per section. Each object becomes one invocation. `assets/json-funcs.jq:parse_args` turns each key into `--key=value`. Arrays are comma-joined, empty strings are dropped, and the `_flags` array becomes bare `--flag` switches.
- `order`: `-1` runs the section immediately (independent). Positive values run in ascending order as a SLURM dependency chain. The first (parent) section's stdout is captured as job IDs (hence the `parsable` flag), and later sections get `--dependency=<ids>`.

Bash does not expand variables inside the output of `jq`. So the `extract` function in `model-agnostic.sh` replaces a literal `$HOME` in JSON values with the real home directory. Every other variable is left as written, on purpose: `$SLURM_TMPDIR` must reach the job script unexpanded so it resolves on the compute node. Use `$HOME` or absolute paths in the JSON, never `./` relative paths. Those resolve against the folder the script is run from, which is how `cluster` used to point at a missing `./etc/clusters/...`; it now uses the full path to `drac.json` inside each tool's repo. Args are word-split unquoted, so values containing spaces will break.

`.gitattributes` forces LF line endings on `*.sh`, `*.jq`, `*.slurm` and `*.json`. A CRLF shebang (`#!/bin/bash\r`) fails on the cluster with a bare `: No such file or directory`. This happens when files are edited on Windows (`core.autocrlf=true`) and copied over.

## Known inconsistencies to check when editing

These are drift between files, so verify them before trusting either side:
- In the meshflow notebook config, the `forcing_to_units` keys use `RDRS_v2.1_*` variable names while `forcing_vars` uses `CaSR_v3.2_*`. The landcover CSV name is `..._2015v3_30m.csv`, but the sample in `4-outputs/` is `..._2020_30m.csv`.
- `2-agnostic/README.md` still mentions the Graham HPC. The cluster is now Fir.

When changing a dataset, variable list, date range or path, update every place that repeats it: the JSON, `2-agnostic/README.md` commands, the meshflow notebook config, and the `README.md` module list. Most READMEs have a "Last edited" date at the bottom that gets bumped when it is updated.
