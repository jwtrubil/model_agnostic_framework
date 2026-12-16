"""Submitting SLURM jobs: our own job scripts and tools that submit themselves.

Every job script written here loads the module collection and activates the
virtual environment itself: SLURM jobs do not inherit the modules loaded in
an interactive shell, which is why easymore's own job submission failed with
"command not found".
"""

from __future__ import annotations

import logging
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

log = logging.getLogger("pipeline")

_JOB_ID = re.compile(r"^\s*(\d+)(?:;\S+)?\s*$")  # sbatch --parsable: "123" or "123;cluster"


class SubmissionError(RuntimeError):
    """A job could not be submitted, or its job ID could not be read."""


def parse_job_id(stdout: str) -> str:
    """Return the SLURM job ID from ``--parsable`` output (last ID-only line)."""
    for line in reversed(stdout.strip().splitlines()):
        match = _JOB_ID.match(line)
        if match:
            return match.group(1)
    raise SubmissionError(f"could not find a SLURM job ID in the output:\n{stdout}")


def dependency_flag(job_ids: Sequence[str]) -> list[str]:
    """``--dependency=afterok:a:b`` for the given jobs (nothing if none)."""
    return [f"--dependency=afterok:{':'.join(job_ids)}"] if job_ids else []


def job_script(
    *,
    name: str,
    account: str,
    resources: dict,
    log_dir: Path,
    module_collection: str,
    venv: Path,
    commands: Sequence[Sequence[str]],
    workdir: Path | None = None,
    done_marker: Path | None = None,
) -> str:
    """Render a self-contained bash job script.

    ``commands`` are argument lists; each is shell-quoted, so values such as
    ``**/*.nc*`` reach the program unexpanded. ``done_marker`` is created only
    if every command succeeded.
    """
    lines = [
        "#!/bin/bash",
        f"#SBATCH --job-name={name}",
        f"#SBATCH --account={account}",
        "#SBATCH --nodes=1",
        f"#SBATCH --cpus-per-task={resources['cpus']}",
        f"#SBATCH --mem={resources['mem']}",
        f"#SBATCH --time={resources['time']}",
        f"#SBATCH --output={log_dir}/%x-%j.out",
        "",
        "# jobs start with a bare environment: load the modules and the venv",
        f"module restore {shlex.quote(module_collection)}",
        f"source {shlex.quote(str(venv).rstrip('/') + '/bin/activate')}",
        "",
        "set -eo pipefail",
    ]
    if workdir is not None:
        lines.append(f"cd {shlex.quote(str(workdir))}")
    lines += [shlex.join([str(a) for a in cmd]) for cmd in commands]
    if done_marker is not None:
        lines.append(f"touch {shlex.quote(str(done_marker))}")
    return "\n".join(lines) + "\n"


def _run(argv: Sequence[str]) -> str:
    try:
        proc = subprocess.run(list(argv), capture_output=True, text=True)
    except FileNotFoundError as err:
        raise SubmissionError(f"cannot run {argv[0]!r}: {err}") from None
    if proc.returncode != 0:
        raise SubmissionError(
            f"{shlex.join(argv)} failed with exit code {proc.returncode}:\n"
            f"{proc.stdout}{proc.stderr}"
        )
    return proc.stdout


@dataclass
class Submitter:
    """Submits jobs, or (``dry_run``) prints what it would submit.

    ``runner`` runs a command and returns its stdout; tests replace it.
    """

    dry_run: bool = False
    runner: Callable[[Sequence[str]], str] = _run
    records: list[dict] = field(default_factory=list)
    _fake: int = 0

    def _next_fake_id(self) -> str:
        self._fake += 1
        return f"DRYRUN{self._fake}"

    def run_tool(self, label: str, argv: Sequence[str]) -> str:
        """Run a tool that submits its own SLURM job (``--submit-job --parsable``)."""
        argv = [str(a) for a in argv]
        log.info("[%s] %s", label, shlex.join(argv))
        job_id = self._next_fake_id() if self.dry_run else parse_job_id(self.runner(argv))
        self.records.append({"label": label, "command": argv, "job_id": job_id})
        log.info("[%s] job %s", label, job_id)
        return job_id

    def submit_script(
        self, label: str, script: str, path: Path, depends_on: Sequence[str] = ()
    ) -> str:
        """Write a job script and submit it with sbatch."""
        argv = ["sbatch", "--parsable", *dependency_flag(depends_on), str(path)]
        log.info("[%s] %s", label, shlex.join(argv))
        if self.dry_run:
            log.info("[%s] job script (not written):\n%s", label, script)
            job_id = self._next_fake_id()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(script)
            job_id = parse_job_id(self.runner(argv))
        self.records.append(
            {
                "label": label,
                "command": argv,
                "script": str(path),
                "depends_on": list(depends_on),
                "job_id": job_id,
            }
        )
        log.info("[%s] job %s", label, job_id)
        return job_id
