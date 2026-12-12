"""Stage A leakage check (manifest section 1): rename-invariant shape collisions between every train index a run may use (0..63,999 per cell) and the 500 test tasks per cell."""
import json, sys
from pathlib import Path
from logistream.core.proof_tasks import generate, shape
from logistream.experiments.stage_a_baselines import GRID
out={}
for cell,c in zip('ABCDEF',GRID):
    train={shape(t.snapshot,t.query) for t in (generate('train',i,c) for i in range(64000))}
    test=[shape(t.snapshot,t.query) for t in (generate('test',i,c) for i in range(500))]
    hits=[i for i,h in enumerate(test) if h in train]
    out[cell]={'train_indices':64000,'test_tasks':500,'collisions':hits}
    print(cell,len(hits),file=sys.stderr)
json.dump(out,open(Path(__file__).resolve().parents[1]/'results'/'stage-a'/'leakage.json','w'),indent=1,sort_keys=True)
