"""Dictionary-free shared-inventory selection on calibrated beam candidates."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from math import exp

# Each digit holds a count below 32. Guard bits detect a negative difference
# independently for each letter when subtracting up to two legal word inventories.
GUARDS = sum(32 << (6*i) for i in range(26))


def packed(counts):
    return sum(c << (6*i) for i,c in enumerate(counts))


@lru_cache(maxsize=250000)
def footprint(word):
    return sum(1 << (6*(ord(c)-65)) for c in word)


def fits(capacity, used):
    return (GUARDS + capacity - used) & GUARDS == GUARDS


@dataclass(frozen=True)
class Candidate:
    word: str
    p: float
    used: int


def candidates(rows, calibration, capacity):
    result=[]
    seen=set()
    for word,_,logit in rows:
        if word in seen:
            raise ValueError('duplicate archived candidate')
        seen.add(word)
        if not 2<=len(word)<=9 or not word.isascii() or not word.isalpha() or not word.isupper():
            raise ValueError(word)
        used=footprint(word)
        if not fits(capacity,used):
            raise ValueError('candidate overdraws rack')
        z=logit*calibration['slope']+calibration['intercepts'][len(word)-2]
        result.append(Candidate(word,1/(1+exp(-z)),used))
    return result


def prefer(best, words, score):
    if score>best[0] or (score==best[0] and (len(words),words)<(len(best[1]),best[1])):
        return score,words
    return best


def single(pool):
    best=(0.,())
    for c in pool:
        best=prefer(best,(c.word,),len(c.word)*c.p)
    return best


def add_pair(best, a, b):
    words=tuple(sorted((a.word,b.word)))
    p=a.p if a.word==b.word else a.p*b.p
    return prefer(best,words,(len(a.word)+len(b.word))*p)


def greedy(pool,capacity):
    best=single(pool)
    if best[1]:
        first=next(c for c in pool if c.word==best[1][0])
        for second in pool:
            if fits(capacity,first.used+second.used):
                best=add_pair(best,first,second)
    return best


def search(pool,capacity):
    best=single(pool)
    groups=defaultdict(list)
    for c in pool:
        groups[len(c.word)].append(c)
        if fits(capacity,2*c.used):
            best=add_pair(best,c,c)
    for group in groups.values():
        group.sort(key=lambda c:(-c.p,c.word))
    for n,left in groups.items():
        for m,right in groups.items():
            if m<n:
                continue
            for a in left:
                # Decreasing first-word probability bounds all remaining pairs.
                if (n+m)*(a.p*right[0].p)<best[0]:
                    break
                for b in right:
                    if (n+m)*(a.p*b.p)<best[0]:
                        break
                    if a.word!=b.word and fits(capacity,a.used+b.used):
                        best=add_pair(best,a,b)
                        # Equal probabilities follow spelling order. The first
                        # feasible partner is optimal for this first word.
                        break
    return best
