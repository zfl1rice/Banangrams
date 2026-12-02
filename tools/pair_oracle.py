"""Offline exact ceilings and grading. Uses the audited per-letter threshold bitset enumeration."""
from collections import Counter, defaultdict
from functools import lru_cache
from string import ascii_uppercase
import numpy as np
from shared_play import fits, footprint


def actual(words,rack,lex):
    usage=Counter(''.join(words))
    valid=(len(words)<=2 and all(2<=len(w)<=9 and w in lex for w in words)
           and all(c in ascii_uppercase and n<=rack[ord(c)-65] for c,n in usage.items()))
    return valid,sum(map(len,words)) if valid else 0


def length_pairs(groups,limit):
    return sorted(((n+m,n,m) for n in groups for m in groups if n<=m and n+m<=limit),reverse=True)


def beam_ceiling(words,capacity,size):
    groups=defaultdict(set)
    for w in words:
        groups[len(w)].add(footprint(w))
    best=max(groups,default=0)
    for score,n,m in length_pairs(groups,min(18,size)):
        if score<=best:
            break
        if any(fits(capacity,x+y) for x in groups[n] for y in groups[m]):
            return score
    return best


def bits(mask):
    return int.from_bytes(np.packbits(mask,bitorder='little').tobytes(),'little')


class LexiconOracle:
    def __init__(self,words):
        self.words=sorted({w for w in words if 2<=len(w)<=9})
        counts=np.array([[w.count(c) for c in ascii_uppercase] for w in self.words],dtype=np.uint8)
        self.thresholds=[[bits(x<=v) for v in range(int(x.max())+1)] for x in counts.T]
        lengths=np.array(list(map(len,self.words)))
        self.lengths={n:bits(lengths==n) for n in range(2,10)}
        self.full=(1<<len(self.words))-1
        self.bytes=(len(self.words)+7)//8

    def mask(self,j,n):
        levels=self.thresholds[j]
        return levels[min(n,len(levels)-1)]

    @lru_cache(maxsize=100000)
    def letters(self,idx):
        return tuple((ord(c)-65,k) for c,k in Counter(self.words[idx]).items())

    def ceiling(self,rack):
        feasible=self.full
        for j,n in enumerate(rack):
            feasible &= self.mask(j,n)
        groups={n:v&feasible for n,v in self.lengths.items() if v&feasible}
        best=max(groups,default=0)
        indices={}
        for score,n,m in length_pairs(groups,min(sum(rack),18)):
            if score<=best:
                break
            if groups[m].bit_count()<groups[n].bit_count():
                n,m=m,n
            if n not in indices:
                data=np.frombuffer(groups[n].to_bytes(self.bytes,'little'),dtype=np.uint8)
                indices[n]=np.flatnonzero(np.unpackbits(data,bitorder='little'))
            for idx in indices[n]:
                partners=groups[m]
                for j,k in self.letters(int(idx)):
                    partners &= self.mask(j,rack[j]-k)
                    if not partners:
                        break
                if partners:
                    return score
        return best
