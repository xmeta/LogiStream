"""Exact transition checker with bounded candidate correction, synthetic finite permutation only."""
import json, numpy as np

def main():
    rows=[]; d=32
    for seed in range(20):
        rng=np.random.default_rng(seed+9000)
        f=rng.permutation(d); P=np.eye(d)[:,f]; noise=rng.normal(size=(d,d)); noise/=np.linalg.norm(noise,2)
        for delta in (.1,.5,1.0,2.0,4.0):
            A=P+delta*noise
            for depth in (8,32,64):
                for mode in ('linear','checked','checked_fallback','exact'):
                    correct=answered=checks=fallbacks=matvecs=exact_steps=0
                    for start in range(d):
                        target=start
                        for _ in range(depth): target=int(f[target])
                        h=np.eye(d)[:,start].copy(); current=start; ok=True
                        for _ in range(depth):
                            if mode=='exact': current=int(f[current]); exact_steps+=1; continue
                            h=A@h; matvecs+=1
                            if mode!='linear':
                                proposed=int(np.argmax(h)); checks+=1
                                expected=int(f[current])
                                if proposed!=expected:
                                    if mode=='checked': ok=False; break
                                    proposed=expected; fallbacks+=1
                                current=proposed; h=np.eye(d)[:,current].copy()
                        if ok:
                            answered+=1
                            correct+=int((int(np.argmax(h)) if mode=='linear' else current)==target)
                    rows.append(dict(seed=seed,delta=delta,depth=depth,mode=mode,total=d,answered=answered,correct=correct,checks=checks,fallbacks=fallbacks,matvecs=matvecs,exact_steps=exact_steps))
    assert all(r['answered']==r['correct'] for r in rows if r['mode']!='linear')
    print(json.dumps({'rows':rows,'note':'checker accesses exact transition; not evidence of cost reduction'},indent=2))
if __name__=='__main__': main()
