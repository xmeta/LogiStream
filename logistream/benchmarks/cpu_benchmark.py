"""Exploratory CPU update-only benchmark. Times are observations, not deterministic fields."""
import json, os, platform, sys, time, random
import numpy as np
from logistream.experiments.experiment import unit
from logistream.experiments.structured_experiment import update
from logistream.experiments.block_experiment import block,D,V

def main():
    rows=[]; names=('delta','delta4','block4','block16','block32','rls','ls')
    for seed in range(20):
        rng=np.random.default_rng(20000+seed); K0=unit(rng,128,D); Y=unit(rng,128,V)
        centers=unit(rng,8,D); K1=K0*.35+centers[np.arange(128)%8]; K1/=np.linalg.norm(K1,axis=1,keepdims=True)
        for regime,K in [('independent',K0),('correlated',K1)]:
            funcs={'delta':lambda:update(K,Y),'delta4':lambda:update(K,Y,passes=4),'rls':lambda:update(K,Y,'rls'),'ls':lambda:update(K,Y,'ls')}
            funcs.update({f'block{b}':lambda b=b:block(K,Y,b) for b in (4,16,32)})
            for f in funcs.values(): f()
            samples={name:[] for name in names}; prng=random.Random(30000+seed)
            for _ in range(5):
                order=list(names); prng.shuffle(order)
                for name in order:
                    start=time.perf_counter_ns(); S=funcs[name](); elapsed=time.perf_counter_ns()-start
                    assert S.shape==(V,D) and np.isfinite(S).all(); samples[name].append(elapsed)
            for name in names: rows.append(dict(seed=seed,regime=regime,method=name,ns=samples[name]))
    summary=[]
    for regime in ('independent','correlated'):
        for name in names:
            vals=np.array([np.median(r['ns']) for r in rows if r['regime']==regime and r['method']==name])/1e6
            summary.append(dict(regime=regime,method=name,median_ms=float(np.median(vals)),p25_ms=float(np.quantile(vals,.25)),p75_ms=float(np.quantile(vals,.75))))
    try:
        cpu=next(line.split(':',1)[1].strip() for line in open('/proc/cpuinfo') if line.startswith('model name'))
    except (OSError,StopIteration): cpu=platform.processor()
    print(json.dumps(dict(environment=dict(cpu=cpu,platform=platform.platform(),python=sys.version.split()[0],numpy=np.__version__,openblas_threads=os.environ.get('OPENBLAS_NUM_THREADS'),affinity_count=len(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else None),note='update only: pre-generated arrays; includes allocation/solver, excludes feature generation and readout; 5 randomized repetitions after warmup per seed; median of seed medians; wall-clock not deterministic',rows=rows,summary=summary),indent=2))
if __name__=='__main__': main()
