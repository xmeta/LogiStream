"""Bounded causal aggregation of synthetic committed SET events.
Not a natural-language parser or a neural network. No future input in update policies.
"""
from dataclasses import dataclass

START, END, BARRIER, PAD = 256,257,258,259

@dataclass(frozen=True)
class Summary:
    count: int
    total: int
    last: int
    def then(self, other):
        return Summary(self.count+other.count,self.total+other.total,other.last)

class Parser:
    """Explicit frames START key value PAD* END; barrier only between frames."""
    def __init__(self, max_pad=32):
        self.phase=0; self.key=None; self.value=None; self.pads=0; self.max_pad=max_pad
    def feed(self,t):
        if type(t) is not int: raise ValueError('token type')
        if self.phase==0:
            if t==BARRIER: return ('barrier',)
            if t!=START: raise ValueError('expected start')
            self.phase=1
        elif self.phase==1:
            if not 0<=t<64: raise ValueError('key')
            self.key=t; self.phase=2
        elif self.phase==2:
            if not 0<=t<255: raise ValueError('value')
            self.value=t; self.phase=3; self.pads=0
        elif t==PAD and self.pads<self.max_pad:
            self.pads+=1
        elif t==END:
            e=('set',self.key,self.value); self.phase=0; self.key=self.value=None; self.pads=0
            return e
        else: raise ValueError('invalid or oversized frame')
        return None

class Hourglass:
    """Same causal parser for all policies; upper state is an exact task statistic.
    fixed: periodic token flush; semantic: age/capacity/barrier flush.
    merge=False retains each event separately. All policies obey the same age/cap.
    """
    def __init__(self, mode, cap=16, age=128, stride=32, merge=True):
        if mode not in ('direct','fixed','semantic') or min(cap,age,stride)<1: raise ValueError('policy')
        self.mode=mode; self.cap=cap; self.age=age; self.stride=stride; self.merge=merge
        self.parser=Parser(); self.pending={}; self.upper={}; self.clock=0; self.oldest=None
        self.events=0; self.batches=0; self.records=0; self.max_pending=0; self.max_lag=0; self.merge_ops=0
    def flush(self):
        if not self.pending: return
        self.max_lag=max(self.max_lag,self.clock-self.oldest); self.batches+=1
        for key,s in self.pending.values():
            self.upper[key]=self.upper[key].then(s) if key in self.upper else s
            self.records+=1
        self.pending.clear(); self.oldest=None
    def feed(self,t):
        self.clock+=1
        if self.oldest is not None and self.clock-self.oldest>=self.age: self.flush()
        e=self.parser.feed(t)
        if e and e[0]=='set':
            _,key,value=e; idx=key if self.merge else self.events
            self.events+=1
            if idx not in self.pending and len(self.pending)==self.cap: self.flush()
            s=Summary(1,value,value)
            if idx in self.pending:
                s=self.pending[idx][1].then(s); self.merge_ops+=1
            if not self.pending: self.oldest=self.clock
            self.pending[idx]=(key,s); self.max_pending=max(self.max_pending,len(self.pending))
            if self.mode=='direct': self.flush()
        if self.mode=='fixed' and self.clock%self.stride==0: self.flush()
        if e and e[0]=='barrier':
            self.flush(); return dict(self.upper)
        return None

class Retainer:
    """Causal bounded latest-value payload. Parser and transient Python overhead are separate.
    No raw log, query, clock or reference map is retained by this object.
    """
    def __init__(self, budget, method):
        if type(budget) is not int or budget<2 or budget%2 or method not in ('raw_suffix','event_suffix','lru','static_table'):
            raise ValueError('retention policy')
        self.method=method; self.data=bytearray([255])*budget
        self.parser=None if method=='raw_suffix' else Parser()
    def feed(self,t):
        if self.method=='raw_suffix':
            self.data[:-2]=self.data[2:]; self.data[-2:]=t.to_bytes(2,'little'); return
        event=self.parser.feed(t)
        if not event or event[0]!='set': return
        _,k,v=event
        if self.method=='static_table':
            if k<len(self.data): self.data[k]=v
        else:
            a=self.data
            if self.method=='lru':
                for i in range(0,len(a),2):
                    if a[i]==k:
                        a[i:-2]=a[i+2:]; a[-2:]=b'\xff\xff'; break
                # Pair order oldest to newest, padding at front. Move any empty pair
                # to the front by removing it before appending the new entry.
                for i in range(0,len(a),2):
                    if a[i]==255:
                        a[i:-2]=a[i+2:]; a[-2:]=bytes((k,v)); return
            a[:-2]=a[2:]; a[-2:]=bytes((k,v))
    def read(self):
        import struct
        blob=bytes(self.data)
        if self.method=='raw_suffix':
            seq=struct.unpack('<'+'H'*(len(blob)//2),blob); out={}
            for i,t in enumerate(seq):
                if t==END:
                    j=i-1
                    while j>=0 and seq[j]==PAD: j-=1
                    if j>=2 and seq[j-2]==START: out[seq[j-1]]=seq[j]
            return out
        if self.method=='static_table': return {k:v for k,v in enumerate(blob[:64]) if v!=255}
        return {k:v for k,v in zip(blob[::2],blob[1::2]) if k!=255}
