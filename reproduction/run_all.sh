#!/usr/bin/env bash
# Re-run every experiment from the repository root and write outputs to reproduced/.
# Usage: bash reproduction/run_all.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p reproduced
export OPENBLAS_NUM_THREADS=1
run() { python -m "logistream.$1" > "reproduced/$2.json"; }
run experiments.experiment reproduced
run experiments.structured_experiment structured_reproduced
run experiments.reasoning_experiment reasoning_reproduced
run experiments.compositional_experiment compositional_reproduced
run experiments.block_experiment block_reproduced
run experiments.demand_experiment demand_reproduced
if [[ "${LOGISTREAM_SKIP_TIMING:-0}" != 1 ]]; then run benchmarks.cpu_benchmark cpu_benchmark_reproduced; fi
run experiments.routing_experiment routing_reproduced
run experiments.budget_experiment budget_reproduced
run experiments.evidence_experiment evidence_reproduced
run experiments.evidence_pilot evidence_pilot_reproduced
run experiments.hourglass_experiment hourglass_reproduced
run experiments.transition_experiment transition_reproduced
if [[ "${LOGISTREAM_SKIP_TIMING:-0}" != 1 ]]; then run benchmarks.transition_benchmark transition_benchmark_reproduced; fi
run experiments.subspace_experiment subspace_reproduced
run experiments.certified_guidance_experiment certified_guidance_reproduced
run experiments.decoupled_memory_experiment decoupled_memory_reproduced
run experiments.sparse_delta_experiment sparse_delta_reproduced
run experiments.latent_compression_experiment latent_compression_reproduced
run experiments.stage_a_baselines stage_a_baselines_reproduced
if [[ "${LOGISTREAM_SKIP_TIMING:-0}" != 1 ]]; then run benchmarks.subspace_benchmark subspace_benchmark_reproduced; fi
python -m unittest discover -s tests -t . -v
python reproduction/verify_reproduction.py
