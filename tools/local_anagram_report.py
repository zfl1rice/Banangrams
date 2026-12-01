"""Grade the saved local pilot responses without making model requests."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import shutil
from statistics import mean,median

from local_anagram_pilot import OUT,LOCAL_MODELS,LEX,KEYS,read,save,digest,baseline
from anagram_grader import grade


def table(p,rows):
    with p.open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def summarize_raw(path,model):
    chunks=[];elapsed=None;err=None
    with path.open(encoding='utf8') as f:
        for line in f:
            try: event=json.loads(line)
            except ValueError:
                err='interrupted write';break
            if 'chunk' in event:chunks.append(event['chunk'])
            if 'elapsed' in event:elapsed=event['elapsed']
            if 'error' in event:err=event['error']
    last=chunks[-1] if chunks else {}
    err=err or last.get('error')
    final=''.join(c.get('message',{}).get('content','') for c in chunks)
    done=last.get('done',False)
    if not done and not err:err='interrupted or unfinished stream'
    if done:assert last.get('model')==model
    return final,dict(elapsed=elapsed,error=err,reported_model=last.get('model'),stop=last.get('done_reason'),
                      input_tokens=last.get('prompt_eval_count'),generated_tokens=last.get('eval_count'),
                      thinking_chars=sum(len(c.get('message',{}).get('thinking','')) for c in chunks),
                      completed_stream=done)


def run(out,astra):
    racks=read(out/'selection.json')['racks']
    baseline(out,racks)
    lex=set(LEX.read_text().upper().splitlines())
    rows=[];lengths=[];paired=[];diffs=[]
    for r in racks:
        rid=r['id'];s=read(out/f'solver-{rid}.json')
        systems={'solver':(s,{})}
        for model in LOCAL_MODELS:
            name=model.split(':')[0]
            txt,meta=summarize_raw(out/f'{name}-{rid}.jsonl',model)
            incomplete=bool(meta['error'] or meta['stop']!='stop')
            result=grade(txt,r['letters'],lex,incomplete)
            stripped=txt.strip()
            fenced=stripped.startswith('```json') and stripped.endswith('```')
            if fenced:
                inner=grade(stripped[7:-3].strip(),r['letters'],lex)
                if inner['complete_json_schema']:
                    assert inner['audit']==result['audit']
                    meta['format']='complete JSON object inside Markdown fence'
            if meta['stop']=='length':result['status']='partial'
            save(out/f'audit-{name}-{rid}.json',dict(metadata=meta,answer=txt,**result))
            systems[name]=(result,meta)
            own=set(result['words']);solver=set(s['words'])
            diffs.append(dict(id=rid,rack=r['letters'],model=model,local_only=sorted(own-solver),solver_only=sorted(solver-own)))
        if r['group']=='reference' and astra:
            a=grade(astra.read_text(encoding='utf-8-sig'),r['letters'],lex)
            systems['astra']=(a,dict(elapsed=94))
            save(out/'audit-astra.json',a)
        scores={}
        for name,(g,m) in systems.items():
            scores[name]=g['score']
            rows.append(dict(id=rid,rack=r['letters'],group=r['group'],third=r['third'],size=r['size'],feasible=r['feasible'],
                             system=name,status=g['status'],complete_json_schema=g['complete_json_schema'],score=g['score'],submissions=g['submissions'],
                             recall=g['score']/r['feasible'],precision=g['score']/g['submissions'] if g['submissions'] else None,
                             **{k:m.get(k) for k in ('elapsed','stop','error','format','input_tokens','generated_tokens','thinking_chars','reported_model')}))
            for k in KEYS:
                hits=[w for w in g['words'] if len(w)==int(k)]
                possible=r['by_length'][k]
                assert len(hits)<=possible
                state=('too few tiles' if int(k)>r['size'] else 'zero feasible' if not possible else 'feasible, none found' if not hits else 'found')
                lengths.append(dict(id=rid,system=name,length=k,size=r['size'],feasible=possible,valid=len(hits),state=state,words=' '.join(hits)))
        paired.append(dict(rack=r['letters'],size=r['size'],feasible=r['feasible'],third=r['third'],qwen3=scores['qwen3'],
                           gemma3=scores['gemma3'],solver=scores['solver'],astra=scores.get('astra',329 if r['group']=='reference' else None)))
    stats=[]
    for name in ('qwen3','gemma3','solver'):
        part=[r for r in rows if r['system']==name and r['group']!='reference']
        assert len(part)==12
        defined=[r['precision'] for r in part if r['precision'] is not None]
        times=[r['elapsed'] for r in part if r['elapsed'] is not None]
        statuses=Counter(r['status'] for r in part)
        stats.append(dict(system=name,racks=12,mean_score=mean(r['score'] for r in part),
                          mean_recall=mean(r['recall'] for r in part),mean_precision=mean(defined) if defined else None,
                          precision_defined=len(defined),valid=sum(r['score'] for r in part),slots=sum(r['submissions'] for r in part),
                          median_seconds=median(times) if times else None,timed_requests=len(times),
                          completed=statuses['completed'],partial=statuses['partial'],failed=statuses['failed']))
    for filename,rr in [('paired',paired),('results',rows),('by-length',lengths),('summary',stats)]:table(out/(filename+'.csv'),rr)
    save(out/'word-differences.json',diffs)
    save(out/'results.json',dict(paired=paired,requests=rows,summary=stats))
    report=['| Rack | Tiles | Feasible words | Third within size group | Qwen3 8B | Gemma3 12B | Seed-11 beam-50 | Astra |',
            '|---|---:|---:|---|---:|---:|---:|---:|']
    for r in paired:
        report.append('| '+' | '.join(str(v) if v is not None else '—' for v in r.values())+' |')
    report+=['','The first row is the separately chosen reference. The other 12 racks form a deliberately stratified pilot. Each size group contributed one low, two middle and one high rack, sampled from equal-rank thirds of positive-answer racks. All 12 have equal weight. These averages describe the pilot sample.','',
             '| System | Mean valid/rack | Mean rack recall | Mean rack precision (defined racks) | Valid / charged slots | Median request s | Completed / partial / failed |',
             '|---|---:|---:|---:|---:|---:|---|']
    for s in stats:
        precision=f"{100*s['mean_precision']:.1f}%" if s['precision_defined'] else 'undefined'
        ms=f"{s['median_seconds']:.1f}" if s['timed_requests'] else '—'
        report.append(f"| {s['system']} | {s['mean_score']:.2f} | {100*s['mean_recall']:.2f}% | {precision} ({s['precision_defined']}/12) | {s['valid']} / {s['slots']} | {ms} | {s['completed']} / {s['partial']} / {s['failed']} |")
    report+=['','Precision counts valid words per charged slot. A zero-submission rack has undefined precision and still contributes its score and recall. Solver completion counts refer to available archived lists.','',
             '### Valid words across the 12 racks by requested length','',
             '| Length | Feasible word-rack pairs | Qwen3 | Gemma3 | Solver |','|---:|---:|---:|---:|---:|']
    fenced=sum(r.get('format')=='complete JSON object inside Markdown fence' for r in rows if r['system']=='gemma3')
    report.insert(report.index('### Valid words across the 12 racks by requested length'),f'Gemma returned a complete JSON object inside Markdown fences on {fenced} of 13 requests. Those wrappers violate the raw-JSON requirement, so the grader marks the format partial. Independent parsing of the enclosed objects reproduced every candidate flag and point.\n')
    for k in KEYS:
        p=[r for r in lengths if r['id']!=racks[0]['id'] and r['length']==k]
        counts=[sum(r['valid'] for r in p if r['system']==name) for name in ('qwen3','gemma3','solver')]
        report.append('| '+' | '.join(map(str,[k,sum(r['feasible'] for r in p if r['system']=='solver'),*counts]))+' |')
    report+=['','### Words missed by one system','']
    for model in LOCAL_MODELS:
        p=[r for r in diffs if r['model']==model and r['id']!=racks[0]['id']]
        examples=sorted({w for r in p for w in r['local_only']},key=lambda w:(-len(w),w))[:8]
        report.append(f"- {model} found {sum(len(r['local_only']) for r in p)} valid word-rack pairs outside the solver lists. The solver found {sum(len(r['solver_only']) for r in p)} absent from this model’s submissions. Local-only examples include {', '.join(examples) if examples else 'none'}.")
    report+=['','word-differences.json lists every word in each direction, including the reference. by-length.csv records the actual words and distinguishes insufficient tiles, zero feasible answers, and feasible lengths with zero hits.','',
             '### Reference and execution','']
    for r in rows:
        if r['group']=='reference' and r['system'] in ('qwen3','gemma3'):
            t=r['elapsed']
            report.append(f"- {r['system']} scored {r['score']} ({r['status']}, {round(t,2) if t is not None else 'unknown'} seconds, stop reason {r['stop']}).")
    report+=['- The archived solver scored 255 of 2,507 feasible words. Astra’s earlier submitted arrays scored 329 under this grader; 94 seconds is user-reported.' if astra else '- Astra’s 329 points and 94 seconds are user-reported.','',
             'Only final-answer content was graded. Raw Ollama JSONL streams preserve reasoning, timing, usage and finish reasons separately. A length stop marks a partial result, including a zero when only reasoning was emitted. Results use one scored request per cell. Warm-ups used a neutral prompt. Inspect config.json, selection.json and the residency snapshots for model digests, settings and sampling boundaries.']
    (out/'report.md').write_text('\n'.join(report)+'\n',encoding='utf8')
    commands=[r'.\.venv\Scripts\python.exe -m unittest discover -s python/tests -p test_anagram_grader.py',
              r'.\.venv\Scripts\python.exe tools/local_anagram_pilot.py --output build/local-pilot-replay',
              r'.\.venv\Scripts\python.exe tools/local_anagram_report.py --output build/local-pilot-replay --astra build/local-anagram-pilot/astra-reference.json',
              r'.\.venv\Scripts\python.exe tools/anagram_grader.py response.json --rack CCDEEGGHLNOOQRRRSTTUV --audit grade.json']
    (out/'reproduce.txt').write_text('From the repository root, with the localhost Ollama server and models from docs/llm-access.md. Reuse the same output path to resume. A pre-existing request log is never sent again.\n'+'\n'.join(commands)+'\n')
    src=out/'source'
    src.mkdir(exist_ok=True)
    for name in ('tools/anagram_grader.py','tools/local_anagram_pilot.py','tools/local_anagram_report.py','python/tests/test_anagram_grader.py'):
        shutil.copy2(name,src/Path(name).name)
    save(out/'artifact-hashes.json',{str(p.relative_to(out)):digest(p) for p in out.rglob('*') if p.is_file() and p.name!='artifact-hashes.json'})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=OUT);p.add_argument('--astra',type=Path)
    args=p.parse_args()
    run(args.output,args.astra or (args.output/'astra-reference.json' if (args.output/'astra-reference.json').exists() else None))
