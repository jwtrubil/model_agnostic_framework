"""Model-agnostic data stage: gistool, datatool and easymore on SLURM.

Each output is a *data product* with a fingerprint of the settings that
determine it. With ``data.reuse: auto`` a product is only resubmitted when
its outputs are missing or its settings changed, so the same extracted data
can be reused by several models or experiments.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import slurm
from .config import Config
from .provenance import RunLog
from .requirements import ForcingPreset, GisRequest, Requirements

log = logging.getLogger("pipeline")

# Expanded by the datatool/gistool job scripts on the compute node, so it is
# passed through literally (no shell is involved in submitting).
NODE_CACHE = "$SLURM_TMPDIR"


@dataclass
class Product:
    key: str  # "gis:landcover", "forcing", "remap"
    settings: dict
    output_dir: Path

    @property
    def fingerprint(self) -> str:
        blob = json.dumps(self.settings, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


@dataclass
class Decision:
    product: Product
    submit: bool
    reason: str

    def as_dict(self) -> dict:
        return {
            "product": self.product.key,
            "action": "submit" if self.submit else "reuse",
            "reason": self.reason,
            "fingerprint": self.product.fingerprint,
            "output_dir": str(self.product.output_dir),
        }


# --- fingerprints ---------------------------------------------------------------
def geofabric_signature(path: Path) -> str:
    """Content hash of the target shapefile (changes if it is re-extracted)."""
    if not path.is_file():
        return f"missing:{path}"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def gis_dir(cfg: Config, req: GisRequest) -> Path:
    return cfg.dirs["gistool"] / req.key


def gis_product(cfg: Config, req: GisRequest, geofabric: str) -> Product:
    settings = {
        "tool": "gistool",
        "dataset": req.dataset,
        "dataset_dir": cfg.data[req.data_key],
        "variable": req.variable,
        "stats": list(req.stats),
        "year": cfg.data["landcover_year"] if req.use_year else None,
        "id": cfg.columns["id"],
        "geofabric": geofabric,
    }
    return Product(f"gis:{req.key}", settings, gis_dir(cfg, req))


def forcing_product(cfg: Config, forcing: ForcingPreset, geofabric: str) -> Product:
    settings = {
        "tool": "datatool",
        "dataset": forcing.dataset,
        "dataset_dir": cfg.data[forcing.data_key],
        "variables": sorted(forcing.variable_names),
        "start": cfg.period.start.isoformat(),
        "end": cfg.period.end.isoformat(),
        "geofabric": geofabric,
    }
    return Product("forcing", settings, cfg.dirs["datatool"])


def remap_product(cfg: Config, forcing: ForcingPreset, target: str, upstream: Product) -> Product:
    settings = {
        "tool": "easymore",
        "variables": sorted(forcing.variable_names),
        "target": target,
        "id": cfg.columns["id"],
        "forcing": upstream.fingerprint,
    }
    return Product("remap", settings, cfg.dirs["easymore"])


# --- output checks ----------------------------------------------------------------
def remap_done_marker(cfg: Config) -> Path:
    return cfg.dirs["easymore"] / ".done"


def outputs_exist(cfg: Config, product: Product) -> bool:
    d = product.output_dir
    if product.key.startswith("gis:"):
        return any(d.glob(f"{cfg.prefix}stats_*.csv"))
    if product.key == "forcing":
        return any(d.rglob("*.nc*"))
    if product.key == "remap":
        return remap_done_marker(cfg).is_file()
    raise ValueError(product.key)


def decide(cfg: Config, product: Product, products: dict, upstream_submitted: bool) -> Decision:
    reuse = cfg.data["reuse"]
    if reuse == "never":
        return Decision(product, True, "data.reuse is 'never'")
    if upstream_submitted:
        return Decision(product, True, "its input is being regenerated in this run")
    if not outputs_exist(cfg, product):
        return Decision(product, True, "no outputs yet")
    if reuse == "always":
        return Decision(product, False, "outputs exist (data.reuse is 'always')")
    record = products.get(product.key)
    if record is None:
        return Decision(product, True, "outputs exist but there is no record of how they were made")
    if record["fingerprint"] != product.fingerprint:
        return Decision(product, True, "settings changed since the outputs were made")
    return Decision(product, False, "outputs exist and match the settings")


# --- commands ---------------------------------------------------------------------
def gistool_command(cfg: Config, req: GisRequest) -> list[str]:
    gistool = Path(cfg.paths["gistool"])
    argv = [
        str(gistool / "extract-gis.sh"),
        f"--dataset={req.dataset}",
        f"--dataset-dir={cfg.data[req.data_key]}",
        f"--variable={req.variable}",
    ]
    if req.use_year:
        year = cfg.data["landcover_year"]
        argv += [f"--start-date={year}", f"--end-date={year}"]
    argv += [
        f"--output-dir={gis_dir(cfg, req)}",
        f"--shape-file={cfg.subbasins}",
        f"--print-geotiff={'true' if req.print_geotiff else 'false'}",
        f"--stat={','.join(req.stats)}",
        f"--cache={NODE_CACHE}",
        f"--prefix={cfg.prefix}",
        f"--fid={cfg.columns['id']}",
        f"--cluster={gistool / 'etc' / 'clusters' / 'drac.json'}",
    ]
    if req.include_na:
        argv.append("--include-na")
    return argv + ["--submit-job", "--parsable"]


def datatool_command(cfg: Config, forcing: ForcingPreset) -> list[str]:
    datatool = Path(cfg.paths["datatool"])
    fmt = "%Y-%m-%dT%H:%M:%S"
    return [
        str(datatool / "extract-dataset.sh"),
        f"--dataset={forcing.dataset}",
        f"--dataset-dir={cfg.data[forcing.data_key]}",
        f"--variable={','.join(forcing.variable_names)}",
        f"--output-dir={cfg.dirs['datatool']}",
        f"--start-date={cfg.period.start.strftime(fmt)}",
        f"--end-date={cfg.period.end.strftime(fmt)}",
        f"--shape-file={cfg.subbasins}",
        f"--cache={NODE_CACHE}",
        f"--prefix={cfg.prefix}",
        f"--cluster={datatool / 'etc' / 'clusters' / 'drac.json'}",
        "--submit-job",
        "--parsable",
    ]


def _folder(path: Path) -> str:
    """Folder path with a trailing slash, which easymore insists on."""
    return str(path).rstrip("/\\") + "/"


def easymore_command(cfg: Config, forcing: ForcingPreset) -> list[str]:
    """easymore run *inside* our job (not via its own --submit-job)."""
    id_col = cfg.columns["id"]
    return [
        "easymore",
        "cli",
        "--case-name=remapped",
        f"--cache={_folder(cfg.dirs['easymore'] / 'cache')}",
        f"--shapefile={cfg.subbasins}",
        f"--shapefile-id={id_col}",
        f"--source-nc={cfg.dirs['datatool']}/**/*.nc*",
        f"--variable-lon={forcing.lon}",
        f"--variable-lat={forcing.lat}",
        f"--variable={','.join(forcing.variable_names)}",
        f"--remapped-var-id={id_col}",
        f"--remapped-dim-id={id_col}",
        f"--output-dir={_folder(cfg.dirs['easymore'])}",
    ]


def easymore_job_script(cfg: Config, forcing: ForcingPreset) -> str:
    return slurm.job_script(
        name=f"{cfg.prefix}easymore",
        account=cfg.cluster["account"],
        resources=cfg.cluster["easymore_job"],
        log_dir=cfg.dirs["log"],
        module_collection=cfg.cluster["module_collection"],
        venv=Path(cfg.cluster["venv"]),
        commands=[easymore_command(cfg, forcing)],
        done_marker=remap_done_marker(cfg),
    )


# --- the stage ----------------------------------------------------------------------
def _clear(cfg: Config, product: Product, dry_run: bool) -> None:
    """Remove stale outputs before regenerating a product.

    Only folders inside the run directory are removed; an overridden folder
    elsewhere is left alone (with a warning), since it may hold other data.
    """
    d = product.output_dir
    if not d.exists():
        return
    if cfg.run_dir.resolve() not in d.resolve().parents:
        log.warning("  not clearing %s (outside %s); old files may remain", d, cfg.run_dir)
        return
    if dry_run:
        log.info("  would clear old outputs in %s", d)
    else:
        log.info("  clearing old outputs in %s", d)
        shutil.rmtree(d)


def plan(cfg: Config, reqs: Requirements, runlog: RunLog) -> list[Decision]:
    """Decide, for every product the model needs, whether to reuse or submit."""
    if reqs.remap_target != "subbasins":
        raise NotImplementedError(f"remap target {reqs.remap_target!r} is not supported yet")
    products = runlog.products()
    geofabric = geofabric_signature(cfg.subbasins)

    decisions = [
        decide(cfg, gis_product(cfg, req, geofabric), products, upstream_submitted=False)
        for req in reqs.gis
    ]
    forcing = forcing_product(cfg, reqs.forcing, geofabric)
    forcing_decision = decide(cfg, forcing, products, upstream_submitted=False)
    remap = remap_product(cfg, reqs.forcing, reqs.remap_target, forcing)
    remap_decision = decide(cfg, remap, products, upstream_submitted=forcing_decision.submit)
    return decisions + [forcing_decision, remap_decision]


def run_data_stage(
    cfg: Config, reqs: Requirements, submitter: slurm.Submitter, runlog: RunLog
) -> tuple[dict[str, str], list[Decision]]:
    """Submit the data products that need (re)making; return {product: job_id}."""
    decisions = plan(cfg, reqs, runlog)
    log.info("data products:")
    for d in decisions:
        log.info("  %-15s %-6s (%s)", d.product.key, "submit" if d.submit else "reuse", d.reason)

    dry = submitter.dry_run
    if not dry:
        cfg.dirs["log"].mkdir(parents=True, exist_ok=True)
    jobs: dict[str, str] = {}
    gis_reqs = {f"gis:{r.key}": r for r in reqs.gis}

    for d in decisions:
        if not d.submit:
            continue
        p = d.product
        _clear(cfg, p, dry)
        if not dry:
            p.output_dir.mkdir(parents=True, exist_ok=True)

        if p.key in gis_reqs:
            job_id = submitter.run_tool(p.key, gistool_command(cfg, gis_reqs[p.key]))
        elif p.key == "forcing":
            job_id = submitter.run_tool(p.key, datatool_command(cfg, reqs.forcing))
        elif p.key == "remap":
            depends = [jobs["forcing"]] if "forcing" in jobs else []
            job_id = submitter.submit_script(
                p.key,
                easymore_job_script(cfg, reqs.forcing),
                cfg.dirs["log"] / f"easymore-{runlog.stamp}.slurm",
                depends_on=depends,
            )
        else:
            raise ValueError(p.key)

        jobs[p.key] = job_id
        runlog.record_product(p.key, p.fingerprint, p.settings, job_id)

    return jobs, decisions


def missing_products(cfg: Config, reqs: Requirements) -> list[str]:
    """Products the model needs whose outputs do not exist (for --stages model)."""
    geofabric = geofabric_signature(cfg.subbasins)
    forcing = forcing_product(cfg, reqs.forcing, geofabric)
    needed = [gis_product(cfg, r, geofabric) for r in reqs.gis] + [
        remap_product(cfg, reqs.forcing, reqs.remap_target, forcing)
    ]
    return [p.key for p in needed if not outputs_exist(cfg, p)]
