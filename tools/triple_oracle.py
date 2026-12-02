"""Exact witness search on accepted inventories. Anagrams share a representative."""
from functools import lru_cache
import numpy as np
from shared_play import footprint,packed
from pair_oracle import bits


@lru_cache(maxsize=100000)
def shape(word):
    return tuple((ord(c)-65,word.count(c)) for c in sorted(set(word)))


class RackOracle:
    def __init__(self, rack, words):
        self.rack=rack
        self.size=sum(rack)
        self.cap=packed(rack)
        representatives={}
        for w in words:
            representatives.setdefault(footprint(w),w)
        self.words=sorted(representatives.values(),key=lambda w:(-len(w),w))
        self.by_shape=representatives
        self.full=(1<<len(self.words))-1
        self.active=[j for j,n in enumerate(rack) if n]
        # threshold[j][k] is the bitset of local spellings requiring <=k copies.
        counts=np.zeros((len(self.words),26),dtype=np.uint8)
        length=np.array(list(map(len,self.words)))
        for i,w in enumerate(self.words):
            for j,k in shape(w):
                counts[i,j]=k
        self.threshold={j:[bits(counts[:,j]<=k) for k in range(rack[j]+1)] for j in self.active}
        self.length={n:bits(length==n) for n in range(2,10)}

    def witness(self,target,slots):
        @lru_cache(None)
        def eligible(target,slots):
            masks=[v for n,v in self.length.items() if 0<=target-n<=9*(slots-1) and target-n!=1]
            result=0
            for v in masks:
                result|=v
            return result

        def visit(cap,slack,target,slots,feasible):
            if not target:
                return ()
            if not slack and slots==1:
                word=self.by_shape.get(cap)
                return (word,) if word is not None else None
            options=feasible & eligible(target,slots)
            if not options:
                return None
            if slots==1:
                return (self.words[(options & -options).bit_length()-1],)
            # Either a word consumes the rarest available letter, or one
            # occurrence is unused. Both branches are exhaustive even with copies.
            j=min((j for j in self.active if (cap>>(6*j))&31),
                  key=lambda j:(options & ~self.threshold[j][0]).bit_count())
            choices=options & ~self.threshold[j][0]
            while choices:
                bit=choices & -choices
                choices^=bit
                w=self.words[bit.bit_length()-1]
                residual=cap-footprint(w)
                partners=feasible
                for letter,k in shape(w):
                    partners &= self.threshold[letter][(residual>>(6*letter))&31]
                rest=visit(residual,slack,target-len(w),slots-1,partners)
                if rest is not None:
                    return (w,*rest)
            if slack:
                residual=cap-(1<<(6*j))
                return visit(residual,slack-1,target,slots,feasible & self.threshold[j][(residual>>(6*j))&31])
            return None

        return visit(self.cap,self.size-target,target,slots,self.full)

    def ceilings(self,old):
        two=self.witness(old,2)
        if two is None:
            raise ValueError('archived two-word ceiling has no witness')
        for score in range(min(self.size,27),old,-1):
            three=self.witness(score,3)
            if three is not None:
                return two,three
        return two,two
