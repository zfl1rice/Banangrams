"""Offline grading, within-stratum paired bootstrap, and reporting."""
import argparse
from collections import Counter,defaultdict
import csv
import json
from pathlib import Path
import shutil
from statistics import mean,median
import numpy as np

from anagram_100 import OUT,BEAMS,LEX,KEYS,read,save,digest
from anagram_grader import grade
from qwen_length_report import evaluate_schema
from local_anagram_report import summarize_raw,table

SYSTEMS=('qwen','gemma','solver')
PAIRS=(('solver','qwen'),('solver','gemma'),('qwen','gemma'))


def ratio(x,y):return x/y if y else None


def complete_sum(items):
    return None if any(x is None for x in items) else sum(items)


def summaries(part):
    measured=[r['seconds'] for r in part if r['seconds'] is not None]
    precisions=[r['precision'] for r in part if r['precision'] is not None]
    return dict(racks=len(part),score=sum(r['valid'] for r in part),valid_per_rack=mean(r['valid'] for r in part),
        recall=mean(r['recall'] for r in part),precision=mean(precisions) if precisions else None,precision_defined=len(precisions),
        pooled_precision=ratio(sum(r['valid'] for r in part),sum(r['slots'] for r in part)),slots=sum(r['slots'] for r in part),
        completed_racks=sum(r['complete'] for r in part),calls=sum(r['calls'] for r in part),completed_calls=sum(r['completed_calls'] for r in part),
        truncated=sum(r['truncated'] for r in part),transport_errors=sum(r['transport_errors'] for r in part),fences=sum(r['fences'] for r in part),
        timed_racks=len(measured),median_seconds=median(measured) if measured else None,
        p95_seconds=float(np.quantile(measured,.95)) if measured else None,seconds=complete_sum([r['seconds'] for r in part]),
        input_tokens=complete_sum([r['input_tokens'] for r in part]),generated_tokens=complete_sum([r['generated_tokens'] for r in part]))


def grade_requests(out,racks,plan):
    with (BEAMS/'per-rack.csv').open() as f:
        archived={r['rack_id']:r for r in csv.DictReader(f) if r['width']=='50' and r['seed']=='11'}
    lex=set(LEX.read_text().upper().splitlines());calls=[];results=[];lengths=[];discoveries=[];paired=[]
    audits=out/'audits';audits.mkdir(exist_ok=True)
    vocabulary={s:set() for s in SYSTEMS}
    for i,r in enumerate(racks,1):
        rid=r['id'];base=dict(order=i,id=rid,letters=r['letters'],size=r['size'],feasible=r['feasible'],group=r['group'],third=r['third'])
        wide=dict(base);wordsets={}
        for system in SYSTEMS:
            group=[];ws=set();charged=0
            if system=='solver':
                g=read(out/f'solver-{rid}.json');ws=set(g['words']);charged=g['submissions']
                assert (charged,len(ws),r['feasible'])==tuple(int(archived[rid][k]) for k in ('proposals','valid','feasible'))
            else:
                model={'qwen':'qwen3:8b','gemma':'gemma3:12b'}[system];spec=plan['models'][model]
                for n in (range(2,10) if system=='qwen' else ['all']):
                    p=out/f"{model.split(':')[0]}-{rid}-{n}.jsonl"
                    with p.open() as f:request=json.loads(f.readline())['request']
                    expected_prompt=spec['prompt'].format(rack_letters=' '.join(r['letters']),length=n)
                    assert request['model']==model and request['messages']==[dict(role='user',content=expected_prompt)] and request['options']==spec['options'] and request.get('think')==spec['think']
                    text,m=summarize_raw(p,model)
                    g=grade(text,r['letters'],lex,interrupted=m['stop']!='stop' or bool(m['error']))
                    schema=evaluate_schema(text,n) if system=='qwen' else g['complete_json_schema']
                    complete=m['stop']=='stop' and schema and not m['error']
                    for e in g['audit']:
                        allowed=n=='all' or str(n)==e['bucket']
                        e['charged_here']=e['slot'] and allowed
                        e['scores_here']=e['valid'] and allowed
                    hits={e['word'] for e in g['audit'] if e['scores_here']}
                    assert ws.isdisjoint(hits)
                    slots=sum(e['charged_here'] for e in g['audit'])
                    ws.update(hits);charged+=slots
                    call=dict(**base,system=system,length=n,valid=len(hits),slots=slots,complete=complete,
                        schema_ok=schema,fence=g['markdown_fence'],natural_stop=m['stop']=='stop',truncated=m['stop']=='length',
                        transport_error=bool(m['error']),retry_count=0,**m)
                    calls.append(call);group.append(call)
                    save(audits/(p.stem+'.json'),dict(metrics=call,answer=text,candidates=g['audit']))
            info=dict(**base,system=system,valid=len(ws),slots=charged,recall=len(ws)/r['feasible'],precision=ratio(len(ws),charged),
                complete=all(c['complete'] for c in group),calls=len(group),completed_calls=sum(c['complete'] for c in group),
                truncated=sum(c['truncated'] for c in group),transport_errors=sum(c['transport_error'] for c in group),fences=sum(c['fence'] for c in group))
            for field,source in [('input_tokens','input_tokens'),('generated_tokens','generated_tokens'),('seconds','elapsed')]:
                info[field]=complete_sum([c[source] for c in group]) if group else None
            info['total_tokens']=complete_sum([info['input_tokens'],info['generated_tokens']])
            results.append(info);wordsets[system]=ws
            vocabulary[system].update(ws)
            for k in ('valid','complete','completed_calls','input_tokens','generated_tokens','total_tokens','seconds'):
                wide[system+'_'+k]=info[k]
            for k in KEYS:
                v=sum(len(w)==int(k) for w in ws);assert v<=r['by_length'][k]
                lengths.append(dict(**base,system=system,length=int(k),answers=r['by_length'][k],valid=v))
        paired.append(wide)
        for system in SYSTEMS:
            only=wordsets[system].difference(*(wordsets[s] for s in SYSTEMS if s!=system))
            discoveries.append(dict(id=rid,letters=r['letters'],system=system,unique_words=sorted(only)))
    global_only={s:sorted(vocabulary[s].difference(*(vocabulary[other] for other in SYSTEMS if other!=s))) for s in SYSTEMS}
    save(out/'globally-unique-spellings.json',global_only)
    return calls,results,lengths,discoveries,paired


def bootstrap(paired,plan,results):
    groups=defaultdict(list)
    for i,r in enumerate(paired):groups[r['group'],r['third']].append(i)
    assert len(groups)==9
    cfg=plan['bootstrap'];rng=np.random.default_rng(cfg['seed'])
    idx=np.hstack([rng.choice(g,(cfg['resamples'],len(g)),replace=True) for g in groups.values()])
    assert idx.shape==(10000,100)
    def interval(values):
        lo,hi=np.quantile(values[idx].mean(axis=1),[.025,.975])
        return dict(mean=float(np.mean(values)),lower=float(lo),upper=float(hi))
    scores={s:np.array([r[s+'_valid'] for r in paired]) for s in SYSTEMS}
    arms=[dict(system=s,**interval(v)) for s,v in scores.items()]
    contrasts=[]
    for a,b in PAIRS:
        d=scores[a]-scores[b]
        contrasts.append(dict(first=a,second=b,wins=int((d>0).sum()),ties=int((d==0).sum()),losses=int((d<0).sum()),**interval(d)))
    secondary=[]
    for s in SYSTEMS:
        rr=[r for r in results if r['system']==s]
        assert [r['id'] for r in rr]==[r['id'] for r in paired]
        valid=scores[s];slots=np.array([r['slots'] for r in rr])
        prec=np.array([np.nan if r['precision'] is None else r['precision'] for r in rr])
        totals=slots[idx].sum(axis=1)
        for metric,point,draws in (
            ('mean_recall',mean(r['recall'] for r in rr),np.array([r['recall'] for r in rr])[idx].mean(axis=1)),
            ('mean_defined_precision',np.nanmean(prec),np.nanmean(prec[idx],axis=1)),
            ('pooled_precision',ratio(int(valid.sum()),int(slots.sum())),np.divide(valid[idx].sum(axis=1),totals,out=np.full(len(idx),np.nan),where=totals>0)),
            ('rack_completion',mean(r['complete'] for r in rr),np.array([r['complete'] for r in rr])[idx].mean(axis=1))):
            lo,hi=np.nanquantile(draws,[.025,.975])
            secondary.append(dict(system=s,metric=metric,estimate=point,lower=float(lo),upper=float(hi)))
    return arms,contrasts,secondary


def report(out):
    plan=read(out/'plan.json');racks=read(out/'selection.json')['racks']
    calls,results,lengths,unique,paired=grade_requests(out,racks,plan)
    assert len(calls)==900 and len(results)==300 and len(paired)==100
    stats=[dict(system=s,**summaries([r for r in results if r['system']==s])) for s in SYSTEMS]
    strata=[];length_stats=[]
    for level,keys in [('size',('group',)),('answer_third',('third',)),('size_x_answer_third',('group','third'))]:
        grouped=defaultdict(list)
        for r in results:grouped[tuple(r[k] for k in keys)+(r['system'],)].append(r)
        for key,part in grouped.items():
            strata.append(dict(level=level,bin='/'.join(key[:-1]),system=key[-1],**summaries(part)))
    for s in SYSTEMS:
        for n in range(2,10):
            rr=[r for r in lengths if r['system']==s and r['length']==n]
            length_stats.append(dict(system=s,length=n,valid=sum(r['valid'] for r in rr),feasible=sum(r['answers'] for r in rr),racks=len(rr)))
    arms,contrasts,secondary=bootstrap(paired,plan,results)
    for name,rs in [('paired',paired),('calls',calls),('rack-metrics',results),('summary',stats),('strata',strata),('length-summary',length_stats),
                    ('rack-lengths',lengths),('score-intervals',arms),('secondary-intervals',secondary),('contrasts',contrasts)]:
        table(out/(name+'.csv'),rs)
    save(out/'unique-words.json',unique)
    un_summary=[]
    for s in SYSTEMS:
        lists=[r['unique_words'] for r in unique if r['system']==s]
        strings=sorted({w for lst in lists for w in lst})
        un_summary.append(dict(system=s,word_rack_pairs=sum(map(len,lists)),distinct_strings=len(strings),examples=sorted(strings,key=lambda w:(-len(w),w))[:8]))
    save(out/'results.json',dict(summary=stats,strata=strata,length_summary=length_stats,score_intervals=arms,secondary_intervals=secondary,contrasts=contrasts,unique=un_summary,paired=paired))
    md=['# Additional 100-rack local evaluation','',
        '| System | Valid words/rack [95% interval] | Mean recall | Mean precision | Pooled precision | Complete racks | Complete calls | Median / p95 seconds per rack |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for s,a in zip(stats,arms):
        latency=f"{s['median_seconds']:.2f} / {s['p95_seconds']:.2f}" if s['timed_racks'] else '—'
        complete=f"{s['completed_calls']}/{s['calls']}" if s['calls'] else 'archived lists'
        md.append(f"| {s['system']} | {a['mean']:.2f} [{a['lower']:.2f}, {a['upper']:.2f}] | {s['recall']:.2%} | {s['precision']:.2%} ({s['precision_defined']}/100) | {s['pooled_precision']:.2%} | {s['completed_racks']}/100 | {complete} | {latency} |")
    md+=['','Each of the 100 additional racks has equal weight in this deliberately stratified 20/20/60 evaluation. The three size groups contain 6–9, 10–15 and exactly 21 tiles respectively. Low, middle and high thirds are relative to size group. The previous 12-rack pilot, its reference rack, and the six calibration racks are excluded.','',
         '| Paired score difference | Mean [95% interval] | First system wins / ties / losses |','|---|---:|---:|']
    for c in contrasts:
        md.append(f"| {c['first']} − {c['second']} | {c['mean']:+.2f} [{c['lower']:+.2f}, {c['upper']:+.2f}] | {c['wins']} / {c['ties']} / {c['losses']} |")
    md+=['','Intervals are percentile intervals from 10,000 paired bootstrap resamples of whole racks within the nine size-by-third strata. Every replicate uses the original number in each stratum and the same indices for every system. They measure rack-sampling uncertainty for these fixed configurations with one generation per call.','',
         '| Requested length | Feasible word-rack pairs | Qwen valid | Gemma valid | Solver valid |','|---:|---:|---:|---:|---:|']
    for n in range(2,10):
        vals=[r for r in length_stats if r['length']==n]
        md.append('| '+' | '.join(map(str,[n,vals[0]['feasible'],*[v['valid'] for v in vals]]))+' |')
    md+=['','| Size / answer third | Racks | Mean Qwen score | Mean Gemma score | Mean solver score |','|---|---:|---:|---:|---:|']
    for name in dict.fromkeys(r['bin'] for r in strata if r['level']=='size_x_answer_third'):
        vals=[r for r in strata if r['level']=='size_x_answer_third' and r['bin']==name]
        md.append(f"| {name} | {vals[0]['racks']} | "+' | '.join(f"{r['valid_per_rack']:.2f}" for r in vals)+' |')
    md+=['','### Unique discoveries','']
    for r in un_summary:
        md.append(f"- {r['system']} alone found {r['word_rack_pairs']:,} accepted word-rack pairs ({r['distinct_strings']:,} distinct spellings across those pairs). Examples: {', '.join(r['examples']) or 'none'}.")
    md+=['','The complete lists are in unique-words.json. Uniqueness compares systems on the identical rack.','',
        '### Cost and completion','',
        'Qwen ran eight independent length-specific calls per rack with thinking off, a 4,096-token cap per call and 8,192-token context. Gemma ran one combined request capped at 948 generated tokens in a 2,048-token context. Both used seed 2026113001. Qwen could spend up to 32,768 generated tokens and repeated the prompt eight times. Each system could submit 50 distinct guesses per length. The solver used the full archived width-50 lists; prior batched GPU timings do not supply a comparable single-rack latency.','']
    for s in stats[:2]:
        md.append(f"- {s['system']}: {s['input_tokens']} input and {s['generated_tokens']} generated tokens; {s['seconds']} measured seconds summed across racks; {s['truncated']} length stops, {s['transport_errors']} transport errors, {s['fences']} fenced responses. No scored request retries.")
    md+=['','A completed rack requires all requested calls to stop naturally with the required JSON structure. Single Markdown fences are accepted and flagged separately. Recoverable guesses from incomplete calls count, invalid distinct guesses consume slots, and every selected rack contributes to the mean. Mean precision excludes racks with zero charged guesses; pooled precision sums hits and charged slots first. Blank usage or latency denotes unavailable measurements. Calls.csv separates transport errors from truncation and format status.','',
        '### Paired racks','',
        '| # | Rack | Tiles | Feasible | Third | Qwen / Gemma / solver valid | Qwen complete calls / 8 | Gemma complete | Qwen input + generated | Gemma input + generated | Qwen / Gemma seconds |',
        '|---:|---|---:|---:|---|---:|---:|---|---:|---:|---:|']
    def time_cell(v):return '—' if v is None else f'{v:.2f}'
    for r in paired:
        md.append(f"| {r['order']} | {r['letters']} | {r['size']} | {r['feasible']} | {r['third']} | {r['qwen_valid']} / {r['gemma_valid']} / {r['solver_valid']} | {r['qwen_completed_calls']}/8 | {r['gemma_complete']} | {r['qwen_input_tokens']} + {r['qwen_generated_tokens']} | {r['gemma_input_tokens']} + {r['gemma_generated_tokens']} | {time_cell(r['qwen_seconds'])} / {time_cell(r['gemma_seconds'])} |")
    (out/'report.md').write_text('\n'.join(md)+'\n',encoding='utf8')
    (out/'reproduce.txt').write_text('From the repository root with the archived inputs and frozen localhost Ollama models. Use a new path for a fresh run, or the existing path to resume without reissuing logged requests.\n'
        '.\\.venv\\Scripts\\python.exe tools/anagram_100.py --output build/local-anagram-100-replay\n'
        'Offline reporting only:\n.\\.venv\\Scripts\\python.exe tools/anagram_100_report.py --output build/local-anagram-100-replay\n')
    src=out/'source';src.mkdir(exist_ok=True)
    for name in ('anagram_100','anagram_100_report','local_anagram_pilot','local_anagram_report','qwen_length_report','anagram_grader','qwen_single_length','qwen_length_pilot','anagram_calibrate','qwen_repetition','llm_access'):
        shutil.copy2(Path('tools')/(name+'.py'),src/(name+'.py'))
    save(out/'artifact-hashes.json',{str(p.relative_to(out)):digest(p) for p in out.rglob('*') if p.is_file() and p.name!='artifact-hashes.json'})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT);report(p.parse_args().output)
