"""Grade only frozen trajectories. Audit inventory, pool provenance and terminal states."""
import csv
from collections import Counter,defaultdict
from contextlib import ExitStack
import json
from statistics import mean
import numpy as np
from pair_calibrate import LEX
from residual_rollout import OUT,FRESH,ARCHIVE,PARENT,SEEDS,MODES,letters,streams_for,beam_rows,original,read,lines,digest,save


def table(name,rows):
    with (OUT/(name+'.csv')).open('w',newline='',encoding='utf8') as f:
        writer=csv.DictWriter(f,list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def grade(r,rounds,m,initial,refresh,lex):
    remaining=Counter(letters(r['rack']))
    pool=set(initial)
    invalid=set()
    introduced=set()
    trace=[]
    for j,play in enumerate(rounds):
        before=''.join(sorted(remaining.elements()))
        if j and m[0]=='B' and len(before)>=2:
            assert before in refresh
            pool.update(refresh[before])
        used=Counter(''.join(play['words']))
        assert len(play['words']) in (1,2,3) and used<=remaining and set(play['words'])<=pool
        remaining-=used
        assert play['remaining']==''.join(sorted(remaining.elements()))
        novel={w for w in play['words'] if w not in initial}
        assert novel==set(play['new']) and (m[0]=='B' or not novel)
        introduced.update(novel)
        bad=set(play['words'])-lex
        invalid.update(bad)
        trace.append(dict(words=play['words'],remaining=play['remaining'],invalid_words=sorted(bad)))
    end=''.join(sorted(remaining.elements()))
    if rounds and m[0]=='B' and len(end)>=2:
        assert end in refresh
        pool.update(refresh[end])
    if len(end)>=2:
        assert not any(Counter(w)<=remaining for w in pool)
    cleared=not end and not invalid
    first=bool(trace and not trace[0]['remaining'] and not trace[0]['invalid_words'])
    return dict(clear=int(cleared),empty_invalid=int(not end and bool(invalid)),stalled=int(bool(end)),
                leftover=len(end),rounds=len(rounds),single_round_clear=int(first),new_clear=int(cleared and bool(introduced)),
                new_words=' '.join(sorted(introduced)),invalid_words=' '.join(sorted(invalid))),trace


def main():
    timing=read(OUT/'frozen-trajectories.json')
    for s in SEEDS:
        assert digest(OUT/f'trajectories-{s}.jsonl')==timing[str(s)]['trajectory_sha256']
        assert digest(OUT/f'residual-beams-{s}.jsonl')==timing[str(s)]['residual_beams_sha256']
    assert digest(LEX)==read(original('config.json'))['lexicon_sha256']
    lex=set(LEX.read_text().splitlines())
    racks=list(lines(FRESH))
    results=[];examples={}
    for s in SEEDS:
        refresh=defaultdict(set)
        for row in lines(OUT/f'residual-beams-{s}.jsonl'):
            refresh[row['rack']].update(w for w,_,_ in row['beam'])
        with ExitStack() as stack:
            streams=streams_for(stack,s)
            for i,(t,r) in enumerate(zip(lines(OUT/f'trajectories-{s}.jsonl'),racks,strict=True)):
                assert t['id']==r['rack_id']
                initial={w for w,_,_ in beam_rows(streams,r)}
                stats={};traces={}
                for m in MODES:
                    d,trace=grade(r,t['modes'][m],m,initial,refresh,lex)
                    assert d['clear']+d['empty_invalid']+d['stalled']==1
                    stats[m]=d;traces[m]=trace
                    results.append(dict(id=t['id'],index=i,seed=s,mode=m,size=r['size'],**d))
                for key,match in [('B gains a valid clear',stats['B0']['clear']>stats['A0']['clear']),
                                  ('B loses a valid clear',stats['B0']['clear']<stats['A0']['clear']),
                                  ('B empties with a nonword',stats['B0']['empty_invalid'] and stats['A0']['stalled']),
                                  ('Both stop with one tile',stats['B0']['leftover']==stats['A0']['leftover']==1)]:
                    if match and (key not in examples or (i,s)<(examples[key]['index'],examples[key]['seed'])):
                        examples[key]=dict(index=i,seed=s,rack=letters(r['rack']),id=t['id'],A=traces['A0'],B=traces['B0'])
    table('per-rack',results)
    save(OUT/'paired-examples.json',examples)
    assert digest(ARCHIVE/'summary.csv')==PARENT['summary.csv']
    with (ARCHIVE/'summary.csv').open() as f:
        refs={(int(r['seed']),r['method']):float(r['clear']) for r in csv.DictReader(f) if r['seed']!='all'}
    assert digest(ARCHIVE/'clearance-21.csv')==PARENT['clearance-21.csv']
    with (ARCHIVE/'clearance-21.csv').open() as f:
        refs21={(int(r['seed']),r['method']):int(r['clear']) for r in csv.DictReader(f) if r['seed']!='all'}
    summaries=[];leftovers=[];pairs=[]
    for pop in ('all','21'):
        sample=[r for r in results if pop=='all' or r['size']==21]
        for s in (*SEEDS,'all'):
            sub=[r for r in sample if s=='all' or r['seed']==s]
            for m in MODES:
                rows=[r for r in sub if r['mode']==m]
                n=len(rows)
                counts={k:sum(r[k] for r in rows) for k in ('clear','empty_invalid','stalled','new_clear','single_round_clear')}
                if pop=='all' and s!='all':
                    assert counts['single_round_clear']==round(refs[s,'three'+m[-1]]*5000)
                if pop=='21' and s!='all':
                    assert counts['single_round_clear']==refs21[s,'three'+m[-1]]
                summaries.append(dict(population=pop,seed=s,mode=m,n=n,**counts,**{k+'_pct':100*v/n for k,v in counts.items()},
                                      rounds=mean(r['rounds'] for r in rows)))
                hist=Counter(r['leftover'] for r in rows if r['stalled'])
                for k,v in sorted(hist.items()):
                    leftovers.append(dict(population=pop,seed=s,mode=m,tiles=k,count=v,pct_stalls=100*v/counts['stalled']))
        # Each row of the array is one starting rack with both paired
        # contrasts and all three model seeds, in original archive order.
        arr=[]
        for b in ('0','3'):
            a=np.array([[r['clear'] for r in sample if r['mode']=='A'+b and r['seed']==s] for s in SEEDS]).T
            g=np.array([[r['clear'] for r in sample if r['mode']=='B'+b and r['seed']==s] for s in SEEDS]).T
            arr.append(g-a)
        matrix=np.column_stack([np.column_stack((delta,delta.mean(1))) for delta in arr])
        rng=np.random.default_rng(2026120103)
        boot=[]
        for _ in range(100):
            ids=rng.integers(0,len(matrix),(100,len(matrix)))
            weights=np.array([np.bincount(ix,minlength=len(matrix)) for ix in ids],dtype=float)
            boot.append(weights@matrix*(100/len(matrix)))
        lo,hi=np.quantile(np.concatenate(boot),[.025,.975],axis=0)
        for j,b in enumerate((0,3)):
            for k,s in enumerate((*SEEDS,'all')):
                d=arr[j] if s=='all' else arr[j][:,k]
                pairs.append(dict(population=pop,bonus=b,seed=s,n=d.size,gains=int((d>0).sum()),losses=int((d<0).sum()),
                                  difference_pp=100*d.mean(),lower=lo[4*j+k],upper=hi[4*j+k]))
    table('summary',summaries)
    table('stalled-leftovers',leftovers)
    table('paired-differences',pairs)
    save(OUT/'results.json',dict(summary=summaries,paired=pairs,leftovers=leftovers,timing=timing))
    report(summaries,pairs,leftovers,examples,timing)


def report(summary,pairs,leftovers,examples,timing):
    txt=['# Clearing a starting rack over multiple rounds','',
         '| Starting racks | Strategy | Bonus | Valid clear | Empty with nonword | Tiles remaining | Mean rounds | Single-round valid clear |',
         '|---|---|---:|---:|---:|---:|---:|---:|']
    for r in summary:
        if r['seed']!='all':continue
        m=r['mode']
        txt.append(f"| {r['population']} | {m[0]} | +{m[1]} | {r['clear_pct']:.2f}% | {r['empty_invalid_pct']:.2f}% | {r['stalled_pct']:.2f}% | {r['rounds']:.3f} | {r['single_round_clear_pct']:.2f}% |")
    txt+=['','A filters the original beams each round. B also generates on the remaining inventory and retains prior candidates that still fit. Each starting rack and seed has equal weight. A round counts one committed play. A stalled trajectory can contain an earlier invalid word.','',
          '| Starting racks | Bonus | B minus A, percentage points [95% interval] | B gains / losses | B valid clears using a new spelling / B valid clears |',
          '|---|---:|---:|---:|---:|']
    for p in pairs:
        if p['seed']!='all':continue
        r=next(r for r in summary if r['population']==p['population'] and r['seed']=='all' and r['mode']=='B'+str(p['bonus']))
        txt.append(f"| {p['population']} | +{p['bonus']} | {p['difference_pp']:+.3f} [{p['lower']:+.3f}, {p['upper']:+.3f}] | {p['gains']:,} / {p['losses']:,} | {r['new_clear']:,} / {r['clear']:,} |")
    txt+=['','There are 15,000 rack-seed evaluations per condition overall and 11,283 on 21-tile racks. Intervals use 10,000 paired whole-rack bootstrap resamples in each population, keeping seeds and both bonus comparisons together. The single-round reference uses the identical initial decision and the frozen lexicon.','',
          '## Leftovers on stalled runs','','| Starting racks | Mode | Remaining tiles : number of stalls |','|---|---|---|']
    for pop in ('all','21'):
        for m in MODES:
            hist=', '.join(f"{r['tiles']}: {r['count']:,}" for r in leftovers if r['population']==pop and r['mode']==m and r['seed']=='all')
            txt.append(f'| {pop} | {m} | {hist} |')
    txt+=['','## Paired traces at +0','']
    for case,ex in examples.items():
        txt.append(f"**{case}.** Starting rack {ex['rack']}, seed {ex['seed']}.")
        txt.append('')
        for m in ('A','B'):
            parts=[]
            for r in ex[m]:
                play=' + '.join(r['words'])
                if r['invalid_words']:play+=' (nonword: '+', '.join(r['invalid_words'])+')'
                parts.append(play+' → '+(r['remaining'] or 'empty'))
            txt.append(f"- {m}: "+' ; '.join(parts))
        txt.append('')
    txt+=['## Inference cost','','| Seed | Unique remaining racks generated | Rack-length beams generated | Additional generation + CNN seconds |','|---:|---:|---:|---:|']
    for s in SEEDS:
        r=timing[str(s)]
        txt.append(f"| {s} | {r['unique_refreshed_racks']:,} | {r['generated_length_lists']:,} | {r['additional_generation_and_cnn_seconds']:.2f} |")
    txt+=['','Identical remaining inventories share a deterministic beam cache within each seed, including across bonuses. Times cover batched, CUDA-synchronized local generation and CNN scoring. Strategy A used zero additional generator calls. Original logits were retained on duplicate spellings. Each trajectory was saved and hashed before offline grading, which independently replayed inventories and candidate provenance. Per-seed results and full leftover distributions are in the CSV files.']
    (OUT/'report.md').write_text('\n'.join(txt)+'\n',encoding='utf8')


if __name__=='__main__':main()


