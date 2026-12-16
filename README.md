# Model-agnostic framework: from a basin outlet to a MESH setup
![Bow River at Calgary Catchment](./0-prerequisites/img/calgary.png)

This repository sets up a hydrological model for any basin from **one
configuration file**. With a single command on the DRAC Fir HPC it:

1. **geofabric:** extracts the sub-basins and rivers upstream of the basin
   outlet from MERIT-Basins (runs immediately);
2. **data:** submits SLURM jobs for [gistool](https://github.com/kasra-keshavarz/gistool)
   (landcover), [datatool](https://github.com/kasra-keshavarz/datatool)
   (CaSR v3.2 forcing) and [easymore](https://github.com/ShervanGharari/EASYMORE)
   (forcing averaged onto each sub-basin). These steps are model-agnostic;
3. **model:** submits a job that builds the
   [MESH](https://github.com/MESH-Model/MESH-Dev) setup with
   [MESHFlow](https://mesh-workflow.readthedocs.io) once the data jobs finish.

The steps are chained with SLURM dependencies. The result is a MESH-ready
folder; running MESH itself is not part of the pipeline yet.

```console
python run.py config/bow-at-calgary.yaml --dry-run   # show what would run
python run.py config/bow-at-calgary.yaml             # run it
```

See [Running the pipeline](#running-the-pipeline) after setting up the
environment below.

# Library requirements
## General
Certain libraries and binary executables are necessary to run the
workflows in this repository. Below necessary libraries for general usage
are mentioned:
```console
1. CDO (Climate Data Operators >=v2.2.1),
2. ecCodes (>=v2.25.0),
3. Expat XML parser (>=v2.4.1),
4. GDAL (>=3.5.1),
5. GEOS (>=3.10.2),
6. HDF5 (>=1.10.6),
7. JasPer (>=2.0.16),
8. libaec (>=1.0.6),
9. libfabric (>=1.10.1),
10. libffi (>=3.3),
11. libgeotiff (>=1.7.1),
12. librttopo (>=1.1.0),
13. libspatialindex (>=1.8.5),
14. libspatilite (>=5.0.1),
15. netcdf-fortran (>=4.5.2),
16. netcdf (>=4.7.4),
17. postgresql (>=12.4),
18. proj (>=9.0.1),
19. python (>=3.10.2),
20. sqlite (>=3.38.5),
21. udunits (>=2.2.28)
```
Each of the above libraries and binaries may need further dependencies. It
is up to the user to assure all requirements are satisfied. Most GNU/Linux
distributions should be able to offer all the libraries above through
their remote package repositories. If not, it is recommended to compile
and store them for future reference.

## DRAC Fir HPC
The necessary modules may be loaded with the following command:
```console
ml load libfabric/1.18.0 hdf5/1.14.2 libaec/1.0.6 boost/1.82.0 mpi4py/4.0.3 \
pmix/4.2.4 netcdf/4.9.2 eccodes/2.31.0 eigen/3.4.0 ipykernel/2023b \
ucc/1.2.0 yaxt/0.10.0 netcdf-fortran/4.6.1 arpack-ng/3.9.1 scipy-stack/2023b \
openmpi/4.1.5 fftw/3.3.10 qt/5.15.11 armadillo/12.6.4 code-server/4.101.2 \
gcc/12.3 cdo/2.2.2 geos/3.12.0 cfitsio/4.3.0 calibre/8.6.0 \
r/4.4.0 antlr/2.7.7 librttopo/1.1.0 brunsli/0.1 libreqda/1.0.1 \
rstudio-server/4.4 libdap/3.20.11 freexl/2.0.0 qhull/2020.2 mlflow/3.8.1 \
python/3.11.5 gsl/2.7 libspatialite/5.1.0 lerc/4.0.0 tensorboard/2.20.0 \
ipython-kernel/3.11 nco/5.1.7 libspatialindex/1.9.3 postgresql/16.0 jupyterlab-apps/1.0 \
hwloc/2.9.1 arrow/14.0.1 udunits/2.2.28 libgeotiff/1.7.1 gdal/3.9.1 java/17.0.6 \
ucx/1.14.1 openrefine/3.9.3 jasper/4.0.0 hdf/4.2.16 rust/1.85.0 proj/9.2.0;
```

# Saving Module Collections
It is recommended to save all loaded modules as a "collection" to be able to restore
them whenever needed. You may save them with:
```console
module save scimods # you can change "scimods" to anything!
```

And, you may restore the collection with:
```console
module restore scimods
```
> [!NOTE]
> Please note that these libraries are necessary
for the Python environment to run smoothly (see below).

# Python requirements
## General
The following list of Python packages are required to run much of the
workflows in this repository. The [requirements_fir.txt](./0-prerequisites/requirements_fir.txt)
file describes the packages necessary to run the workflows.

To download this repository on the `$HOME` directory:
```console
git clone https://github.com/kasra-keshavarz/maf-training.git $HOME/github-repos/maf
```

You may create Python virtual environments (after assuring all
the modules are loaded) on HPCs, to isolate the environment
to execute the workflows. On HPCs, typically, it is recommended to use
your `$HOME` directory, so a path like the following is recommended:
```console
python -m venv $HOME/virtual-envs/scienv
```

After creating the virtual environment, you can activate the environment
with:
```console
source $HOME/virtual-envs/scienv/bin/activate
```
And your shell prompt, should look like this:
```console
(scienv) foo@bar: ~$ # this is how your HPC will look
```

After the activation of the virtual environment, you may install any
Python package within the environment. To install those we need for
the modelling workflows:
```console
pip install -r $HOME/github-repos/maf/0-prerequisites/requirements_fir.txt
```

Once the `scienv` is ready, you may add the virtual environment
to the Jupyter Lab as a kernel using the following command:
```console
python -m ipykernel install --name "scienv" --user
```

Once added as a kernel, you should your virtual environment within your
Jupyter sessions.
![Virtual environment within a Jupyter Session](./0-prerequisites/img/jupyter-venv.png)

## Tools
The data stage calls datatool and gistool from their own repositories:
```console
git clone https://github.com/kasra-keshavarz/datatool.git $HOME/github-repos/datatool
git clone https://github.com/kasra-keshavarz/gistool.git $HOME/github-repos/gistool
```

# Running the pipeline
## 1. Write a config for your basin
Copy the example and edit it. It is the only file you need to change:
```console
cp config/bow-at-calgary.yaml config/my-basin.yaml
```
The settings you will usually change:

| Setting | Meaning |
|---|---|
| `basin.name` | Name of the output folder and prefix of the output files |
| `basin.outlet` | Latitude and longitude of the outlet (e.g. the gauge) |
| `basin.merit_pfaf` | MERIT-Basins `pfaf_level_02` layer(s) containing the basin (71 for southern Alberta and BC) |
| `period.start`, `period.end` | Forcing period, in UTC |
| `cluster.account` | Your SLURM account, e.g. `rrg-alpie` or `def-yourpi` |
| `gauges` | Streamflow gauges for `MESH_input_streamflow.txt`: `id`, `lat`, `lon` and the published drainage area `area_km2` (optional, used as a check). Without it, the outlet is used |

To use an existing geofabric instead of extracting one from MERIT-Basins,
set `basin.subbasins` and `basin.rivers` (and `basin.columns` if its column
names differ from MERIT's). Every setting is explained in the example config.
`$HOME` and other environment variables can be used in any value.

## 2. Check, then run
Load your modules and activate `scienv`, then from the repository folder:
```console
python run.py config/my-basin.yaml --dry-run
```
This checks that every input path exists and prints each command and job
script without running or submitting anything. When it looks right:
```console
python run.py config/my-basin.yaml
```
The geofabric is extracted straight away, then the jobs are submitted. The
command prints the job IDs and how to watch them:
```console
squeue -u $USER
sacct -j <job ids> --format=JobID,JobName%30,State,ExitCode,Elapsed
```

## 3. Outputs
Everything for a basin is written to `<paths.output_root>/<basin.name>/`:
```
geofabric/          sub-basins, rivers and boundary shapefiles
gistool/landcover/  landcover fractions per sub-basin
datatool/           CaSR forcing subset to the basin
easymore/           forcing averaged onto each sub-basin
models/mesh/        the MESH setup (drainage database, forcing, .ini files,
                    MESH_input_streamflow.txt with the configured gauges)
_workflow_log/      run logs, job scripts and SLURM logs, a copy of the
                    config used, the git commit, and products.json
```

## Rerunning and reusing data
* **Rerun a single stage** with `--stages`, e.g. rebuild only the MESH setup
  after the data exists, here instead of as a job:
  ```console
  python run.py config/my-basin.yaml --stages mesh --local
  ```
* **Reuse extracted data.** With `data.reuse: auto` (the default), each data
  product (landcover, forcing, remapped forcing) is only extracted again if its
  outputs are missing or the settings that determine it changed. Changing
  only the model settings, or setting `experiment: <name>` to build a second
  setup in `models/mesh-<name>/`, reuses the existing data. `--dry-run` shows
  which products would be reused or submitted. Use `reuse: never` to force
  re-extraction.
* **Re-extract the geofabric** with `--force`.

## Streamflow gauges
Each gauge in `gauges` is placed on the sub-basin whose polygon contains it,
at that sub-basin's coordinates in the drainage database, so MESH reports
flow at exactly that sub-basin. The log compares the modelled upstream area
at each gauge with `area_km2` and warns when they differ by more than 20%:
that usually means the gauge sits just beside the river, in a side
catchment, and its coordinates need moving onto the main stem. The file
has one row of `-1` (no observation) per simulation day; replace them with
observed daily flows (m³/s) to compare against in MESH's outputs.

## Tests
The tests need no HPC access (SLURM is faked); pytest is in
`requirements_fir.txt`:
```console
python -m pytest tests
```

# Troubleshooting: notebooks can't see HPC module packages
**Symptom:** Python packages import fine in the terminal (with modules loaded and
`scienv` activated), but the same imports fail in a Jupyter or Positron notebook.

**Why:** modules loaded with `ml load`/`module restore` only apply to the
shell they were loaded in. A notebook kernel started by JupyterLab or
Positron does not inherit them. Some packages, such as GDAL's Python
bindings, come from the modules rather than from `pip`, so the kernel cannot find them.

**Diagnose:** run this in a notebook cell:
```python
import sys, os
print(sys.executable)
print(os.environ.get("PYTHONPATH"))
```
and this in the terminal where imports work:
```console
which python; echo $PYTHONPATH
```
* If the notebook's executable is not `~/virtual-envs/scienv/bin/python`,
  the kernel is wrong. Activate `scienv` and re-run
  `python -m ipykernel install --name "scienv" --user`, then select the
  `scienv` kernel.
* If the executable is correct but the notebook's `PYTHONPATH` is missing
  `/cvmfs/soft.computecanada.ca/easybuild/python/site-packages`, the
  kernel started without your modules. Apply the fix below.

**Fix:** load the module collection in every shell, including the
one that starts the notebook server:
1. With all the modules above loaded, save them once:
   ```console
   module save scimods
   ```
2. Add this line near the top of `~/.bashrc`. It must come *before* any line
   such as `[[ $- != *i* ]] && return`:
   ```console
   module restore scimods > /dev/null 2>&1
   ```
3. Restart whatever launches the kernel:
   * **Positron:** "Reload Window" is not enough, because the remote server keeps its
     old environment. Close Positron and run
     `pkill -u $USER -f positron-server` on the cluster, then reconnect.
     Select `~/virtual-envs/scienv/bin/python` in the interpreter picker.
   * **JupyterLab:** restart the session and the kernel. (If you don't want
     to edit `.bashrc`, you can instead load the modules each session from the
     **Softwares** panel in the left sidebar, then restart the kernel.)
4. Re-run the diagnosis cell. `PYTHONPATH` should now include the
   `easybuild/python/site-packages` path.

> [!NOTE]
> * Re-run `module save scimods` whenever you change the module set, then
>   restart the server/kernel.
> * Every new shell, including SLURM batch jobs that read `.bashrc`,
>   will now load these modules. If another job behaves strangely, check
>   whether these modules conflict with the ones it loads.
> * Use login nodes only for setup and small tests. Run heavier steps on a
>   compute node (`salloc`, or DRAC's JupyterHub).

Last edited: December 16, 2026
