"""Summaries, within-rack contrasts and joint seed-preserving bootstrap."""
from collections import defaultdict
import csv,json,time
import numpy as np
from triple_run import OUT,SEEDS,FRESH,lines,read,save,digest

METHODS=('two0','three0','two3','three3','append0','append3')
CONTRASTS=(('three0','two0'),('three3','two3'),('two3','two0'),('three3','three0'),
           ('three0','append0'),('three3','append3'))


def table(name,rows):
    with (OUT/(name+'.csv')).open('w',newline='') as f:
        writer=csv.DictWriter(f,list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summary(data):
    def avg(k):return np.mean([float(r[k]) for r in data]).item()
    return dict(n=len(data),tiles=avg('tiles'),clear=avg('clear'),attempt=avg('attempt'),invalid=avg('invalid'),
                score=avg('score'),beam=avg('beam'),lexicon=avg('lexicon'),beam_score=avg('beam_score'),lex_score=avg('lex_score'),
                selection_gap=avg('beam')-avg('tiles'),generation_gap=avg('lexicon')-avg('beam'),
                **{f'plays_{i}':sum(int(r['count'])==i for r in data) for i in range(4)})


def main():
    with (OUT/'per-rack.csv').open() as f:
        data=list(csv.DictReader(f))
    assert len(data)==90000
    grouped=defaultdict(list)
    for r in data:grouped[r['method'],int(r['seed'])].append(r)
    racks=list(lines(FRESH))
    for group in grouped.values():
        assert [r['id'] for r in group]==[r['rack_id'] for r in racks]
    totals=[];large=[];cal=[];contrasts=[];columns=[]
    for m in METHODS:
        for seed in (*SEEDS,'all'):
            group=grouped[m,seed] if seed!='all' else [r for s in SEEDS for r in grouped[m,s]]
            totals.append(dict(method=m,seed=seed,**summary(group)))
            big=[r for r in group if r['size']=='21']
            assert len(big)==3761*(3 if seed=='all' else 1)
            counts={k:sum(int(r[k]) for r in big) for k in ('lex_clear','beam_clear','clear')}
            large.append(dict(method=m,seed=seed,n=len(big),**counts,
                              **{k+'_rate':v/len(big) for k,v in counts.items()},
                              conditional=counts['clear']/counts['beam_clear'] if counts['beam_clear'] else None))
            for repeated in (0,1):
                bins=defaultdict(list)
                for r in group:
                    if r['count']=='3' and int(r['repeated'])==repeated:
                        bins[min(9,int(float(r['p'])*10))].append(r)
                for j in range(10):
                    bucket=bins[j]
                    cal.append(dict(method=m,seed=seed,repeated=repeated,lower=j/10,upper=(j+1)/10,
                                    n=len(bucket),predicted=np.mean([float(r['p']) for r in bucket]) if bucket else None,
                                    observed=np.mean([1-int(r['invalid']) for r in bucket]) if bucket else None))
    for a,b in CONTRASTS:
        metrics=('tiles','clear_per100','attempt_per100','invalid_per100','changed_per100')
        metrics+=(('score',) if a[-1]==b[-1] else ('score_common_plus3',))
        pairs=[]
        for seed in SEEDS:
            left,right=grouped[a,seed],grouped[b,seed]
            mat=np.column_stack([[float(l[k])-float(r[k]) for l,r in zip(left,right)] for k in ('tiles','clear','attempt','invalid')]
                                +[[l['words']!=r['words'] for l,r in zip(left,right)]])
            mat[:,1:]*=100
            if 'score' in metrics:
                mat=np.column_stack((mat,[float(l['score'])-float(r['score']) for l,r in zip(left,right)]))
            else:
                mat=np.column_stack((mat,mat[:,0]+3*mat[:,1]/100))
            pairs.append(mat)
        for seed,mat in zip((*SEEDS,'all'),[*pairs,np.mean(pairs,axis=0)]):
            for j,k in enumerate(metrics):
                contrasts.append(dict(first=a,second=b,seed=seed,metric=k,mean=mat[:,j].mean()))
                columns.append(mat[:,j])
    matrix=np.array(columns).T
    rng=np.random.default_rng(2026120102)
    boot=[]
    for _ in range(100):
        indices=rng.integers(0,5000,(100,5000))
        weights=np.array([np.bincount(i,minlength=5000) for i in indices],dtype=float)
        boot.append(weights@matrix/5000)
    lo,hi=np.quantile(np.concatenate(boot),[.025,.975],axis=0)
    for row,l,h in zip(contrasts,lo,hi):
        row.update(lower=l,upper=h)
    samples={}
    for i,rack in enumerate(racks):
        for s in SEEDS:
            for name,a,b in [('joint_beats_append','three0','append0'),('bonus_changes_outcome','three3','three0')]:
                if name in samples:continue
                x,y=grouped[a,s][i],grouped[b,s][i]
                match=(int(x['tiles'])>int(y['tiles'])) if name=='joint_beats_append' else x['clear']!=y['clear'] or x['tiles']!=y['tiles']
                if match:
                    samples[name]=dict(letters=''.join(chr(65+j)*n for j,n in enumerate(rack['rack'])),first=x,second=y)
    assert round(next(r['tiles'] for r in totals if r['method']=='two0' and r['seed']=='all'),3)==11.575
    for name,rows in [('summary',totals),('paired-contrasts',contrasts),('clearance-21',large),('triple-validity',cal)]:
        table(name,rows)
    save(OUT/'results.json',dict(conditions=totals,contrasts=contrasts,clearance21=large,examples=samples))
    save(OUT/'examples.json',samples)
    report(totals,large,contrasts,samples)


def report(totals,large,contrasts,samples):
    overall={r['method']:r for r in totals if r['seed']=='all'}
    d={ (r['first'],r['second'],r['metric']):r for r in contrasts if r['seed']=='all'}
    names={'two':'Joint, up to two','three':'Joint, up to three','append':'Append to best up-to-two play'}
    text=['# Shared-tile planning and the rack-clear bonus','',
          '| Selector | Clear bonus | Valid tiles/rack | Successful clears | Attempted clears | Invalid plays | Realized points/rack |',
          '|---|---:|---:|---:|---:|---:|---:|']
    for m,r in overall.items():
        text.append(f"| {names[m[:-1]]} | +{m[-1]} | {r['tiles']:.3f} | {r['clear']:.2%} | {r['attempt']:.2%} | {r['invalid']:.2%} | {r['score']:.3f} |")
    text+=['','Each of the 5,000 racks and each of the three seeds receives equal weight. The six selectors share the original-rack beam and frozen calibrator within each rack and seed. The two-word, zero-bonus selector reproduced all 15,000 archived plays, expected scores and actual tile scores.','',
           '| Paired comparison | Tiles gained [95% interval] | Extra clears / 100 [95% interval] | Extra invalid plays / 100 [95% interval] | Selections changed |',
           '|---|---:|---:|---:|---:|']
    for a,b in CONTRASTS:
        def interval(k):
            r=d[a,b,k]
            return f"{r['mean']:+.3f} [{r['lower']:+.3f}, {r['upper']:+.3f}]"
        text.append(f"| {a} minus {b} | {interval('tiles')} | {interval('clear_per100')} | {interval('invalid_per100')} | {d[a,b,'changed_per100']['mean']:.2f}% |")
    text+=['','The suffix denotes the bonus. Intervals use 10,000 paired resamples of whole racks, holding all seeds and conditions together. Score differences at a fixed bonus are in paired-contrasts.csv. Across bonuses, tiles and successful clears give a common scale.','',
           '## 21-tile racks','',
           '| Selector | Lexicon permits clear | Beam permits clear | Achieved clear | Achieved given beam clear |',
           '|---|---:|---:|---:|---:|']
    for r in large:
        if r['seed']!='all':continue
        cells=[f"{r[k]:,}/{r['n']:,} ({r[k+'_rate']:.2%})" for k in ('lex_clear','beam_clear','clear')]
        cond=f"{r['conditional']:.2%}" if r['conditional'] is not None else 'undefined'
        text.append(f"| {r['method']} | "+' | '.join(cells)+f" | {cond} |")
    text+=['','These are rack-seed counts across the same 3,761 racks. The full-lexicon count is shared across seeds. See clearance-21.csv for each seed individually.','',
           '| Selector | Beam ceiling | Full ceiling | Selection gap | Generation gap | Empty / single / pair / triple |',
           '|---|---:|---:|---:|---:|---:|']
    for m,r in overall.items():
        sizes=' / '.join(f"{r['plays_'+str(i)]:,}" for i in range(4))
        text.append(f"| {m} | {r['beam']:.3f} | {r['lexicon']:.3f} | {r['selection_gap']:.3f} | {r['generation_gap']:.3f} | {sizes} |")
    text+=['','## Examples','']
    for name,ex in samples.items():
        x,y=ex['first'],ex['second']
        text.append(f"- {ex['letters']}, seed {x['seed']}. {y['method']} chose {y['words']} ({y['tiles']} valid tiles, {y['score']} points). {x['method']} chose {x['words']} ({x['tiles']} valid tiles, {x['score']} points).")
    text+=['','## Verification and interpretation','',
           'Joint search enumerated distinct-spelling multiplicity patterns with probability upper bounds and exact inventory checks. The append selector held the earlier play fixed. The scorer used one probability factor per spelling and exact consumption for each copy. No lexicon labels or ceilings entered selection. All six plays were frozen and hashed before grading. Predicted joint scores equaled or exceeded append and two-word scores in every paired comparison.',
           '', 'The ceiling search kept one representative per anagram inventory and considered each feasible word consuming a chosen remaining letter, plus skipping that letter when unused tiles were allowed. Every maximum has a graded witness. The two-word maxima came from the archived experiment. The fixtures compare exact search and oracle feasibility with exhaustive enumeration.',
           '', 'triple-validity.csv reports counts and mean predicted versus observed validity in ten fixed bins, separately for repeated spellings. summary.csv, paired-contrasts.csv and clearance-21.csv include per-seed values and equal-seed summaries. Archived beams supply local frozen-model inference; selection and oracle timings are in selection-complete.json and oracle-timing.json.']
    text+=['','## Did the bonus pay off?','']
    for a,b in [('two3','two0'),('three3','three0')]:
        row=d[a,b,'score_common_plus3']
        text.append(f"When both sets of plays are graded with the same +3 payoff, switching from {b} to {a} changed realized points per rack by {row['mean']:+.3f} (95% interval {row['lower']:+.3f} to {row['upper']:+.3f}).")
    text+=['','The bonus induced more successful clears and more invalid plays. It changed fewer than one in 100 decisions under either word limit.']
    text+=['','## Triple validity','',
           '| Selector | Spellings | Triples | Mean predicted validity | Observed validity |',
           '|---|---|---:|---:|---:|']
    with (OUT/'triple-validity.csv').open() as f:
        bins=list(csv.DictReader(f))
    for m in ('three0','three3','append0','append3'):
        for rep in ('0','1'):
            rows=[r for r in bins if r['seed']=='all' and r['method']==m and r['repeated']==rep and int(r['n'])]
            n=sum(int(r['n']) for r in rows)
            if n:
                pred=sum(float(r['predicted'])*int(r['n']) for r in rows)/n
                obs=sum(float(r['observed'])*int(r['n']) for r in rows)/n
                label='all distinct' if rep=='0' else 'includes copies'
                text.append(f"| {m} | {label} | {n:,} | {pred:.2%} | {obs:.2%} |")
    costs=read(OUT/'oracle-timing.json')
    select_sec=sum(r['seconds'] for r in read(OUT/'selection-complete.json').values())
    text+=['',f"Selection took {select_sec:.1f} seconds for all six methods across 15,000 rack-seed evaluations. Exact ceilings and witnesses took {costs['lexicon_seconds']:.1f} seconds for the shared lexicon and {costs['beam_seconds']:.1f} seconds for the three sets of beams. These timers exclude archive reads and report generation."]
    (OUT/'report.md').write_text('\n'.join(text)+'\n',encoding='utf8')


if __name__=='__main__':
    main()


