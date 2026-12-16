#!/bin/bash
#SBATCH --cpus-per-task=4
#SBATCH --nodes=1
#SBATCH --time=16:00:00
#SBATCH --mem=16000M
#SBATCH --job-name=easymore
#SBATCH --account=rrg-alpie

# easymore appends its own `#SBATCH --error/--output` lines and the
# `easymore conf ...` command after this file. Because SLURM ignores
# `#SBATCH` lines that follow a command, the job log goes to
# `slurm-<jobid>.out` in the directory the job was submitted from.

# the job starts with a bare environment: load the saved module
# collection and activate the Python virtual environment
module restore scimods
source $HOME/virtual-envs/scienv/bin/activate
