"""Provenance: what was run, with which config and code, and how each data
product was made (used to decide whether existing data can be reused).

Everything goes to ``<output_root>/<basin>/_workflow_log/``:

- ``run-<stamp>.log``       log of this run
- ``config-<stamp>.yaml``   exact copy of the config used
- ``manifest-<stamp>.json`` commands, job IDs, git commit
- ``products.json``         fingerprint + job ID of every data product
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import REPO_ROOT
from .config import Config

log = logging.getLogger("pipeline")


def setup_logging(logfile: Path | None = None) -> None:
    """Log to stdout, and to ``logfile`` if given."""
    log.handlers.clear()
    log.setLevel(logging.INFO)
    log.propagate = False
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(stream)
    if logfile is not None:
        logfile.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(logfile, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        log.addHandler(handler)


def git_info() -> dict:
    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(
                ["git", "-C", str(REPO_ROOT), *args],
                capture_output=True,
                text=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError):
            return None
        return out.stdout.strip()

    status = git("status", "--porcelain")
    return {
        "commit": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(status) if status is not None else None,
    }


class RunLog:
    """Records one invocation of the pipeline. Writes nothing in a dry run."""

    def __init__(self, cfg: Config, dry_run: bool = False):
        self.cfg = cfg
        self.dry_run = dry_run
        self.dir = cfg.dirs["log"]
        self.stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.config_copy = cfg.source
        self.git = git_info()

    @property
    def products_file(self) -> Path:
        return self.dir / "products.json"

    def start(self, stages: list[str]) -> None:
        if self.dry_run:
            setup_logging(None)
            log.info("DRY RUN: nothing is written or submitted")
        else:
            setup_logging(self.dir / f"run-{self.stamp}.log")
            self.config_copy = self.dir / f"config-{self.stamp}.yaml"
            shutil.copyfile(self.cfg.source, self.config_copy)
        log.info("basin %s, model %s, stages %s", self.cfg.name, self.cfg.model_label, ",".join(stages))
        log.info("outputs in %s", self.cfg.run_dir)
        if self.git["commit"]:
            dirty = " (uncommitted changes)" if self.git["dirty"] else ""
            log.info("code: %s %s%s", self.git["branch"], self.git["commit"][:10], dirty)

    # --- data product records ----------------------------------------------
    def products(self) -> dict:
        if self.products_file.is_file():
            with open(self.products_file, encoding="utf-8") as f:
                return json.load(f)
        return {}

    def record_product(self, key: str, fingerprint: str, settings: dict, job_id: str) -> None:
        if self.dry_run:
            return
        products = self.products()
        products[key] = {
            "fingerprint": fingerprint,
            "job_id": job_id,
            "submitted": datetime.now().isoformat(timespec="seconds"),
            "settings": settings,
        }
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.products_file, "w", encoding="utf-8") as f:
            json.dump(products, f, indent=2, default=str)

    # --- end of run ----------------------------------------------------------
    def finish(self, stages: list[str], records: list[dict], decisions: list[dict]) -> None:
        if self.dry_run:
            return
        manifest = {
            "time": self.stamp,
            "config": str(self.cfg.source),
            "config_copy": str(self.config_copy),
            "stages": stages,
            "git": self.git,
            "data_products": decisions,
            "jobs": records,
        }
        with open(self.dir / f"manifest-{self.stamp}.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, default=str)
