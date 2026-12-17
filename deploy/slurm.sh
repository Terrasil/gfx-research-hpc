#!/usr/bin/env bash
#SBATCH --job-name=gfxhpc
#SBATCH --nodes=2
#SBATCH --ntasks=2
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=4
#SBATCH --time=00:15:00
#SBATCH --output=gfxhpc-%j.log

# Submit from the shared project root after preparing Python, MPI and the CPU worker.
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:?Submit with sbatch deploy/slurm.sh}"
job_id="${SLURM_JOB_ID:?Missing Slurm job ID}"
python_bin="$PWD/.venv/bin/python"
if [[ ! -x "$python_bin" || ! -x build/bin/gfxhpc_cpu ]]; then
    echo "Prepare .venv and build the CPU worker before submitting." >&2
    exit 1
fi

mkdir -p results
config="configs/research/cluster-cpu.toml"

launcher=(mpirun --map-by ppr:1:node --bind-to none "$python_bin" -m gfxhpc.mpi)
"${launcher[@]}" doctor
"${launcher[@]}" verify "$config"
"${launcher[@]}" run "$config" --out "results/slurm-$job_id"
