#!/usr/bin/env python
"""Set up a basin for a hydrological model from one config file.

Stages:
  geofabric  subset MERIT-Basins upstream of the outlet (runs here)
  data       gistool + datatool + easymore as chained SLURM jobs
  model      build the model setup (a SLURM job after the data, or --local)

Examples:
  python run.py config/bow-at-calgary.yaml --dry-run
  python run.py config/bow-at-calgary.yaml
  python run.py config/bow-at-calgary.yaml --stages model --local
"""

from __future__ import annotations

import argparse
import logging
import shlex
import sys
from pathlib import Path

from pipeline import REPO_ROOT, agnostic, geofabric, models, slurm
from pipeline.config import ConfigError, Config, check_paths, load
from pipeline.provenance import RunLog, setup_logging

STAGES = ("geofabric", "data", "model")
log = logging.getLogger("pipeline")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("config", type=Path, help="basin config (YAML)")
    parser.add_argument(
        "--stages",
        default=",".join(STAGES),
        help="comma-separated stages to run (default: all). "
        "The model's name (e.g. 'mesh') is accepted for 'model'.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be extracted and submitted; write and submit nothing",
    )
    parser.add_argument(
        "--force", action="store_true", help="re-extract the geofabric even if it exists"
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="run the model stage here instead of as a SLURM job "
        "(only when the data products already exist)",
    )
    parser.add_argument(
        "--no-check-paths",
        action="store_true",
        help="skip checking that the input paths in the config exist",
    )
    return parser.parse_args(argv)


def parse_stages(text: str, model: str) -> list[str]:
    stages = []
    for item in (s.strip() for s in text.split(",") if s.strip()):
        item = "model" if item == model else item
        if item not in STAGES:
            raise ConfigError(f"unknown stage {item!r}; choose from {', '.join(STAGES)} or {model}")
        stages.append(item)
    return [s for s in STAGES if s in stages]  # always run in pipeline order


def model_job_script(cfg: Config, config_path: Path) -> str:
    return slurm.job_script(
        name=f"{cfg.prefix}{cfg.model}",
        account=cfg.cluster["account"],
        resources=cfg.cluster["model_job"],
        log_dir=cfg.dirs["log"],
        module_collection=cfg.cluster["module_collection"],
        venv=Path(cfg.cluster["venv"]),
        workdir=REPO_ROOT,
        commands=[["python", "-m", f"pipeline.models.{cfg.model}", str(config_path)]],
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    setup_logging(None)  # replaced by RunLog.start once the config is known
    try:
        cfg = load(args.config)
        stages = parse_stages(args.stages, cfg.model)
        if not stages:
            raise ConfigError("no stages selected")
        if not args.no_check_paths:
            check_paths(cfg, set(stages))
        model = models.get(cfg.model)
        reqs = model.requirements(cfg)

        runlog = RunLog(cfg, dry_run=args.dry_run)
        runlog.start(stages)
        submitter = slurm.Submitter(dry_run=args.dry_run)
        jobs: dict[str, str] = {}
        decisions: list = []

        if "geofabric" in stages:
            geofabric.extract(cfg, force=args.force, dry_run=args.dry_run)

        if "data" in stages:
            jobs, decisions = agnostic.run_data_stage(cfg, reqs, submitter, runlog)

        if "model" in stages:
            if "data" not in stages:
                missing = agnostic.missing_products(cfg, reqs)
                if missing and not args.dry_run:
                    raise ConfigError(
                        f"data product(s) {', '.join(missing)} are missing; "
                        "run the data stage first"
                    )
            if args.local:
                if jobs:
                    raise ConfigError(
                        "--local cannot be used while data jobs are still running; "
                        "rerun with --stages model --local once they finish"
                    )
                if args.dry_run:
                    log.info("[%s] would build %s here in %s", cfg.model, cfg.model, cfg.dirs["model"])
                else:
                    model.build(cfg)
            else:
                # only wait for the products the model reads (remap already waits for forcing)
                depends = [job for key, job in jobs.items() if key != "forcing"]
                submitter.submit_script(
                    cfg.model,
                    model_job_script(cfg, runlog.config_copy),
                    cfg.dirs["log"] / f"{cfg.model}-{runlog.stamp}.slurm",
                    depends_on=depends,
                )

        runlog.finish(stages, submitter.records, [d.as_dict() for d in decisions])

    except (ConfigError, FileNotFoundError, slurm.SubmissionError, NotImplementedError, ValueError) as err:
        log.error("error: %s", err)
        return 1

    if submitter.records and not args.dry_run:
        ids = ",".join(r["job_id"] for r in submitter.records)
        log.info("")
        log.info("submitted jobs %s. Watch them with:", ids)
        log.info("  squeue -u $USER")
        log.info("  sacct -j %s --format=JobID,JobName%%30,State,ExitCode,Elapsed", shlex.quote(ids))
        log.info("job logs: %s", cfg.dirs["log"])
    if not args.dry_run and "model" in stages:
        log.info("model setup will be in %s", cfg.dirs["model"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
