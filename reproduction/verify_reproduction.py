"""Compare all result fields except environment metadata; reject missing or extra fields."""
import json, math
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
SAVED=ROOT/'results'
REPRO=ROOT/'reproduced'


def compare(a,b,path='$'):
    if type(a) is not type(b): raise AssertionError(f'{path}: type mismatch')
    if isinstance(a,dict):
        if a.keys()!=b.keys(): raise AssertionError(f'{path}: keys differ')
        return sum(compare(a[k],b[k],path+'.'+k) for k in a if not(path=='$' and k=='environment'))
    if isinstance(a,list):
        if len(a)!=len(b): raise AssertionError(f'{path}: length mismatch')
        return sum(compare(x,y,f'{path}[{i}]') for i,(x,y) in enumerate(zip(a,b)))
    if isinstance(a,float):
        if not math.isfinite(a) or not math.isfinite(b) or not math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-10): raise AssertionError(f'{path}: {a} != {b}')
    elif a!=b: raise AssertionError(f'{path}: {a} != {b}')
    return 1

if __name__=='__main__':
    for a,b in [('results.json','reproduced.json'),('structured_results.json','structured_reproduced.json'),('reasoning_results.json','reasoning_reproduced.json'),('compositional_results.json','compositional_reproduced.json'),('block_results.json','block_reproduced.json'),('demand_results.json','demand_reproduced.json'),('routing_results.json','routing_reproduced.json'),('budget_results.json','budget_reproduced.json'),('evidence_results.json','evidence_reproduced.json'),('evidence_pilot_results.json','evidence_pilot_reproduced.json'),('hourglass_results.json','hourglass_reproduced.json'),('transition_results.json','transition_reproduced.json'),('subspace_results.json','subspace_reproduced.json'),('certified_guidance_results.json','certified_guidance_reproduced.json'),('stage_a_baselines.json','stage_a_baselines_reproduced.json'),('decoupled_memory_results.json','decoupled_memory_reproduced.json'),('sparse_delta_results.json','sparse_delta_reproduced.json'),('latent_compression_results.json','latent_compression_reproduced.json')]:
        n=compare(json.loads((SAVED/a).read_text()),json.loads((REPRO/b).read_text()))
        print(f'PASS {a}: {n} scalar fields (environment excluded)')
