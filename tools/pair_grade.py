"""Offline grading and paired analysis. Requires all three frozen selection files."""
import csv
import json
import time
from collections import defaultdict
from contextlib import ExitStack
from statistics import mean
import numpy as np

from pair_calibrate import OUT, CONFIG, LEX, BEAMS, FRESH, SEEDS, LENGTHS, digest, read, save, lines
from pair_oracle import LexiconOracle, actual, beam_ceiling
from shared_play import packed


def table(name,rows):
    with (OUT/(name+'.csv')).open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def summarize(rows):
    def avg(k):
        return mean(r[k] for r in rows)
    values=dict(rack_seed_pairs=len(rows),racks=len({r['id'] for r in rows}),
                greedy=avg('greedy'),search=avg('search'),gain=avg('gain'),beam=avg('beam'),lexicon=avg('lexicon'),
                greedy_gap=avg('beam')-avg('greedy'),search_gap=avg('beam')-avg('search'),
                generation_gap=avg('lexicon')-avg('beam'))
    for label,sign in [('wins',1),('ties',0),('losses',-1)]:
        values[label]=sum(np.sign(r['gain'])==sign for r in rows).item()
    for method in ('greedy','search'):
        counts=[r[method+'_words'] for r in rows]
        for k,n in enumerate(('empty','single','pair')):
            values[method+'_'+n]=counts.count(k)
        values[method+'_invalid']=sum(not r[method+'_valid'] for r in rows)
        values[method+'_copies']=sum(r[method+'_copy'] for r in rows)
        possible=[r for r in rows if r['lexicon']==r['size']]
        values['clearable_pairs']=len(possible)
        values[method+'_cleared']=sum(r[method]==r['size'] for r in possible)
    return values


def main():
    complete=read(OUT/'selection-complete.json')
    assert all(digest(OUT/f'selections-{s}.jsonl')==complete[str(s)]['selection_sha256'] for s in SEEDS)
    racks=list(lines(FRESH))
    lex=set(LEX.read_text().splitlines())
    t=time.perf_counter()
    oracle=LexiconOracle(lex)
    ceilings=[oracle.ceiling(r['rack']) for r in racks]
    costs={'full_lexicon_oracle_seconds':time.perf_counter()-t,'beam_oracle_seconds':0.}
    table('lexicon-ceilings',[dict(id=r['rack_id'],size=r['size'],ceiling=v) for r,v in zip(racks,ceilings,strict=True)])
    output=[]
    bins=defaultdict(list)
    examples={}
    for seed in SEEDS:
        with ExitStack() as stack:
            streams={n:stack.enter_context((BEAMS/f'candidates-{seed}-50-{n}.jsonl').open()) for n in LENGTHS}
            plays=lines(OUT/f'selections-{seed}.jsonl')
            for i,(rack,sel,ceiling) in enumerate(zip(racks,plays,ceilings,strict=True)):
                rid=rack['rack_id']
                assert sel['id']==rid
                allowed=set()
                for n,f in streams.items():
                    if n<=rack['size']:
                        beam=json.loads(next(f))
                        assert beam['id']==f'{rid}:{n}'
                        allowed.update(w for w,_,_ in beam['beam'] if w in lex)
                t=time.perf_counter()
                upper=beam_ceiling(allowed,packed(rack['rack']),rack['size'])
                costs['beam_oracle_seconds']+=time.perf_counter()-t
                assert upper<=ceiling<=min(rack['size'],18)
                row=dict(id=rid,index=i,seed=seed,size=rack['size'],beam=upper,lexicon=ceiling)
                for method in ('greedy','search'):
                    prediction,words=sel[method]
                    ok,tiles=actual(words,rack['rack'],lex)
                    assert tiles<=upper
                    copy=len(words)==2 and words[0]==words[1]
                    row.update({method:tiles,method+'_valid':ok,method+'_words':len(words),method+'_copy':copy,
                                method+'_play':' '.join(words),method+'_expected':prediction})
                    if len(words)==2:
                        p=prediction/sum(map(len,words))
                        bins[method,copy,min(9,int(p*10))].append((p,ok))
                row['gain']=row['search']-row['greedy']
                output.append(row)
                for key,match in [('helps',row['gain']>0),('hurts',row['gain']<0),('beam_limits',upper<ceiling)]:
                    if match and (key not in examples or (i,seed)<(examples[key]['index'],examples[key]['seed'])):
                        examples[key]=dict(row,rack=''.join(chr(65+j)*c for j,c in enumerate(rack['rack'])))
    table('per-rack',output)
    summary=[dict(seed=s,**summarize([r for r in output if r['seed']==s])) for s in SEEDS]
    summary.append(dict(seed='all',**summarize(output)))
    table('summary',summary)
    table('rack-sizes',[dict(size=n,**summarize([r for r in output if r['size']==n])) for n in sorted({r['size'] for r in output})])
    cal=[]
    for method in ('greedy','search'):
        for same in (False,True):
            for j in range(10):
                entries=bins[method,same,j]
                cal.append(dict(method=method,repeated=same,lower=j/10,upper=(j+1)/10,count=len(entries),
                                predicted=mean(p for p,_ in entries) if entries else None,
                                observed=mean(ok for _,ok in entries) if entries else None))
    table('pair-validity',cal)
    gains=np.array([r['gain'] for r in output]).reshape(3,5000)
    rack_means=gains.mean(axis=0)
    rng=np.random.default_rng(2026120101)
    res=np.concatenate([rack_means[rng.integers(0,5000,(100,5000))].mean(1) for _ in range(100)])
    ci=np.quantile(res,[.025,.975]).tolist()
    save(OUT/'results.json',dict(summary=summary,paired_95_interval=ci,examples=examples,timing=dict(selection=complete,**costs)))
    print(json.dumps(dict(results=summary[-1],paired_95_interval=ci,timing=costs)),flush=True)


if __name__=='__main__':
    main()
