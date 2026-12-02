"""Exact expected-score search. Each factor describes one distinct spelling and its multiplicity."""
from collections import defaultdict
from itertools import product
from math import prod
from shared_play import fits, prefer

BONUSES=(0,3)


def probability(words, lookup):
    return prod(lookup[w].p for w in sorted(set(words)))


def value(words, lookup, size, bonus):
    tiles=sum(map(len,words))
    return probability(words,lookup)*(tiles+bonus*(tiles==size)) if words else 0.


def append(best,pool,lookup,cap,size,bonus):
    fixed=best[1]
    used=sum(lookup[w].used for w in fixed)
    for c in pool:
        if fits(cap,used+c.used):
            ws=tuple(sorted((*fixed,c.word)))
            best=prefer(best,ws,value(ws,lookup,size,bonus))
    return best


def groups_for(pool,cap):
    groups=defaultdict(list)
    for c in pool:
        for copies in (1,2,3):
            if fits(cap,c.used*copies):
                groups[len(c.word),copies].append((c.p,c.word,c.used*copies))
    for group in groups.values():
        group.sort(key=lambda x:(-x[0],x[1]))
    return groups


def patterns(groups,limit,size):
    # Partitions of spelling multiplicities separate AAB, AAA, and ABC.
    layouts={2:((1,), (2,), (1,1)),3:((3,), (1,2), (1,1,1))}
    result=[]
    lengths=range(2,10)
    for copies in layouts[limit]:
        for ns in product(lengths,repeat=len(copies)):
            if any(ns[i]>ns[i+1] and copies[i]==copies[i+1] for i in range(len(ns)-1)):
                continue
            keys=tuple(zip(ns,copies))
            tiles=sum(n*k for n,k in keys)
            if tiles<=size and all(k in groups for k in keys):
                result.append((tiles,keys,prod(groups[k][0][0] for k in keys)))
    return result


def maximize(best,patterns,groups,cap,size,bonus,lookup):
    ordered=sorted(((top*(tiles+bonus*(tiles==size)),tiles,keys) for tiles,keys,top in patterns),reverse=True)
    for bound,tiles,keys in ordered:
        if bound+1e-12<best[0]:
            break
        payout=tiles+bonus*(tiles==size)
        suffix=[1.]*(len(keys)+1)
        for j in reversed(range(len(keys))):
            suffix[j]=suffix[j+1]*groups[keys[j]][0][0]

        def visit(i,used,prob,words,start):
            nonlocal best
            group=groups[keys[i]]
            last=i+1==len(keys)
            best_last=-1.
            for idx in range(start,len(group)):
                p,w,need=group[idx]
                if p<best_last or prob*p*suffix[i+1]*payout+1e-12<best[0]:
                    break
                if w in words or not fits(cap,used+need):
                    continue
                ws=words+(w,)*keys[i][1]
                if last:
                    play=tuple(sorted(ws))
                    best=prefer(best,play,value(play,lookup,size,bonus))
                    best_last=p
                else:
                    visit(i+1,used+need,prob*p,ws,idx+1 if keys[i]==keys[i+1] else 0)
        visit(0,0,1.,(),0)
    return best


def select(pool,cap,size):
    lookup={c.word:c for c in pool}
    groups=groups_for(pool,cap)
    pairs=patterns(groups,2,size)
    triples=patterns(groups,3,size)
    result={}
    for b in BONUSES:
        two=maximize((0.,()),pairs,groups,cap,size,b,lookup)
        extra=append(two,pool,lookup,cap,size,b)
        three=maximize(extra,triples,groups,cap,size,b,lookup)
        assert three[0]>=extra[0]>=two[0]
        for method,chosen in [('two',two),('append',extra),('three',three)]:
            score,words=chosen
            result[f'{method}{b}']=dict(words=words,expected=score,p=probability(words,lookup) if words else None)
    return result

