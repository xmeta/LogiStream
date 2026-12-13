"""Reference suite in historical execution order. Timings have no baseline."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Job:
    name: str
    module: str
    output: str
    baseline: str | None = None


JOBS = (
    Job('experiment', 'logistream.experiments.experiment', 'reproduced.json', 'results.json'),
    Job('structured', 'logistream.experiments.structured_experiment', 'structured_reproduced.json', 'structured_results.json'),
    Job('reasoning', 'logistream.experiments.reasoning_experiment', 'reasoning_reproduced.json', 'reasoning_results.json'),
    Job('compositional', 'logistream.experiments.compositional_experiment', 'compositional_reproduced.json', 'compositional_results.json'),
    Job('block', 'logistream.experiments.block_experiment', 'block_reproduced.json', 'block_results.json'),
    Job('demand', 'logistream.experiments.demand_experiment', 'demand_reproduced.json', 'demand_results.json'),
    Job('cpu_benchmark', 'logistream.benchmarks.cpu_benchmark', 'cpu_benchmark_reproduced.json'),
    Job('routing', 'logistream.experiments.routing_experiment', 'routing_reproduced.json', 'routing_results.json'),
    Job('budget', 'logistream.experiments.budget_experiment', 'budget_reproduced.json', 'budget_results.json'),
    Job('evidence', 'logistream.experiments.evidence_experiment', 'evidence_reproduced.json', 'evidence_results.json'),
    Job('evidence_pilot', 'logistream.experiments.evidence_pilot', 'evidence_pilot_reproduced.json', 'evidence_pilot_results.json'),
    Job('hourglass', 'logistream.experiments.hourglass_experiment', 'hourglass_reproduced.json', 'hourglass_results.json'),
    Job('transition', 'logistream.experiments.transition_experiment', 'transition_reproduced.json', 'transition_results.json'),
    Job('transition_benchmark', 'logistream.benchmarks.transition_benchmark', 'transition_benchmark_reproduced.json'),
    Job('subspace', 'logistream.experiments.subspace_experiment', 'subspace_reproduced.json', 'subspace_results.json'),
    Job('certified_guidance', 'logistream.experiments.certified_guidance_experiment', 'certified_guidance_reproduced.json', 'certified_guidance_results.json'),
    Job('stage_a_baselines', 'logistream.experiments.stage_a_baselines', 'stage_a_baselines_reproduced.json', 'stage_a_baselines.json'),
    Job('subspace_benchmark', 'logistream.benchmarks.subspace_benchmark', 'subspace_benchmark_reproduced.json'),
)
