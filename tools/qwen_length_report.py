"""Offline report for the single-length 13-rack Qwen rerun."""
import csv
from pathlib import Path
from statistics import mean
import shutil

from qwen_length_pilot import OUT,PILOT,MODEL,TEMPLATE,summarize_raw,read,save,digest,grade,LEX,evaluate,table,inspect
from qwen_repetition import OLD as COMBINED


def csvrows(p):
    with p.open(newline='') as f:return list(csv.DictReader(f))


def report(out):
    plan=read(out/'plan.json');racks=plan['racks'];opts=read(out/'frozen.json')['options']
    prior={r['rack']:r for r in csvrows(PILOT/'paired.csv')}
    combined={r['rack']:r for r in csvrows(COMBINED/'usage.csv')}
    lex=set(LEX.read_text().upper().splitlines())
    calls=[];paired=[];comparisons=[];words_by_length=[]
    for r in racks:
        group=[]
        for n in range(2,10):
            p=out/f"scored-{r['id']}-{n}.jsonl"
            metrics,text,_,_=inspect(p,r,n,opts,lex)
            answer=grade(text,r['letters'],lex,metrics['stop']!='stop')
            for entry in answer['audit']:
                entry['requested_bucket']=entry['bucket']==str(n)
                entry['charged_here']=entry['requested_bucket'] and entry['slot']
                entry['scores_here']=entry['requested_bucket'] and entry['valid']
            entries=[e for e in answer['audit'] if e['requested_bucket']]
            valid={e['word'] for e in entries if e['scores_here']}
            charged=sum(e['charged_here'] for e in entries)
            assert metrics['valid']==len(valid)<=r['by_length'][str(n)]
            status=('complete' if metrics['complete'] else 'partial' if text.strip() or metrics['stop']=='length' else 'failed')
            schema_ok=evaluate_schema(text,n)
            record={k:v for k,v in metrics.items() if k!='curve'}
            record.update(id=r['id'],feasible=r['by_length'][str(n)],submissions=charged,fence=answer['markdown_fence'],
                          schema_ok=schema_ok,status=status,wrong_bucket_entries=len(answer['audit'])-len(entries))
            calls.append(record);group.append(record)
            save(out/f"audit-{r['id']}-{n}.json",dict(result=record,answer=text,candidates=answer['audit']))
        def count(k):return sum(x[k] for x in group)
        def cost(k):return sum(x[k] for x in group) if all(x[k] is not None for x in group) else None
        hits=count('valid');slots=count('submissions')
        old_text,old_meta=summarize_raw(COMBINED/(r['id']+'.jsonl'),MODEL)
        old=grade(old_text,r['letters'],lex,old_meta['stop']!='stop')
        assert old['score']==int(combined[r['letters']]['valid'])
        ps=prior[r['letters']]
        row=dict(id=r['id'],rack=r['letters'],group=r['group'],size=r['size'],feasible=r['feasible'],qwen_split=hits,qwen_combined=old['score'],
                 gemma=int(ps['gemma3']),solver=int(ps['solver']),astra=int(ps['astra']) if ps['astra'] else None,
                 valid_delta=hits-old['score'],entries=count('entries'),duplicates=count('duplicates'),submissions=slots,
                 recall=hits/r['feasible'],precision=hits/slots if slots else None,completed_calls=count('complete'),
                 completed_rack=count('complete')==8,partial_calls=sum(g['status']=='partial' for g in group),
                 length_stops=sum(g['stop']=='length' for g in group),fences=count('fence'),input_tokens=cost('input_tokens'),
                 generated_tokens=cost('generated_tokens'),seconds=cost('elapsed'))
        row['total_tokens']=row['input_tokens']+row['generated_tokens'] if row['input_tokens'] is not None and row['generated_tokens'] is not None else None
        paired.append(row)
        for name,source,seconds,inp,gen,complete in [
            ('qwen_combined',old,old_meta['elapsed'],old_meta['input_tokens'],old_meta['generated_tokens'],old_meta['stop']=='stop' and old['complete_json_schema']),
            ('gemma',read(PILOT/f"audit-gemma3-{r['id']}.json"),None,None,None,None),('solver',read(PILOT/f"solver-{r['id']}.json"),None,None,None,None)]:
            if name=='gemma':
                raw,meta=summarize_raw(PILOT/f"gemma3-{r['id']}.jsonl",'gemma3:12b')
                assert source['words']==grade(raw,r['letters'],lex)['words']
                seconds,inp,gen=meta['elapsed'],meta['input_tokens'],meta['generated_tokens']
                complete=meta['stop']=='stop' and grade(raw,r['letters'],lex)['complete_json_schema']
            assert source['score']==row[name]
            comparisons.append(dict(system=name,id=r['id'],group=r['group'],valid=source['score'],recall=source['score']/r['feasible'],
                                    precision=source['score']/source['submissions'] if source['submissions'] else None,
                                    seconds=seconds,input_tokens=inp,generated_tokens=gen,complete=complete))
            for n in range(2,10):
                words_by_length.append(dict(system=name,group=r['group'],rack=r['letters'],length=n,valid=sum(len(w)==n for w in source['words'])))
        for g in group:words_by_length.append(dict(system='qwen_split',group=r['group'],rack=r['letters'],length=g['length'],valid=g['valid']))
    table(out/'calls.csv',calls);table(out/'paired.csv',paired);table(out/'archived-comparators.csv',comparisons)
    table(out/'by-length.csv',words_by_length)
    pilot=paired[1:];assert len(pilot)==12 and paired[0]['group']=='reference'
    def summary(p):
        return dict(racks=len(p),calls=8*len(p),mean_score=mean(r['qwen_split'] for r in p),
            recall=mean(r['recall'] for r in p),precision=mean(r['precision'] for r in p if r['precision'] is not None),
            precision_defined=sum(r['precision'] is not None for r in p),complete_calls=sum(r['completed_calls'] for r in p),
            complete_racks=sum(r['completed_rack'] for r in p),length_stops=sum(r['length_stops'] for r in p),
            entries=sum(r['entries'] for r in p),duplicates=sum(r['duplicates'] for r in p),
            **{k:sum(r[k] for r in p) for k in ['input_tokens','generated_tokens','seconds']})
    stats=summary(pilot);ref=summary(paired[:1])
    agg=[dict(system='qwen_split',mean_score=stats['mean_score'],recall=stats['recall'],precision=stats['precision'])]
    for name in ('qwen_combined','gemma','solver'):
        sub=[c for c in comparisons if c['system']==name and c['group']!='reference']
        agg.append(dict(system=name,mean_score=mean(c['valid'] for c in sub),recall=mean(c['recall'] for c in sub),
                        precision=mean(c['precision'] for c in sub if c['precision'] is not None)))
    save(out/'results.json',dict(pilot=stats,reference=ref,comparisons=agg,racks=paired))
    audit=read(out/'truncations.json');decision=read(out/'frozen.json')
    md=['# Qwen single-length benchmark','',
        f"The practice audit flagged {decision['eligible_extensions']} of {len(audit)} truncated calls. Frozen settings were {opts['num_predict']:,} generated tokens per call and {opts['num_ctx']:,} context tokens, with thinking disabled. The extension rule used practice responses alone.",'',
        '| Practice rack | Length | Distinct at 75%, 87.5%, 100% | Charged at end | Valid at end | Duplicate entries / entries | Longest identical run |',
        '|---|---:|---|---:|---:|---:|---:|']
    for a in audit:
        md.append(f"| {a['rack']} | {a['length']} | "+', '.join(str(p['distinct']) for p in a['curve'])+f" | {a['curve'][-1]['charged']} | {a['valid']} | {a['duplicates']} / {a['entries']} | {a['longest_identical_run']} |")
    if not decision['eligible_extensions']:
        md+=['','None satisfied the requirement to add a distinct proposal in each final eighth while below the cap. No additional practice requests were sent.']
    md+=['','Positions use the corresponding fractions of nonempty server content chunks, scaled to the exact total generated-token count. The stream contains no per-chunk token offsets. Only complete recoverable proposals in the requested bucket count. Charged counts include invalid guesses among the first 50 distinct proposals. truncations.csv gives every checkpoint.','',
         '## Twelve deliberately stratified pilot racks','',
         '| Rack | Qwen split | Qwen combined | Gemma | Solver | Complete calls / 8 | Input + generated tokens | Seconds |',
         '|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in pilot:md.append(f"| {r['rack']} | {r['qwen_split']} | {r['qwen_combined']} | {r['gemma']} | {r['solver']} | {r['completed_calls']} | {r['input_tokens']} + {r['generated_tokens']} | {r['seconds']:.2f} |")
    md+=['','| System | Mean valid/rack | Mean recall | Mean precision |','|---|---:|---:|---:|']
    for a in agg:md.append(f"| {a['system']} | {a['mean_score']:.2f} | {a['recall']:.2%} | {a['precision']:.2%} |")
    md+=['',f"Qwen completed {stats['complete_calls']}/96 calls and {stats['complete_racks']}/12 whole racks. {stats['length_stops']} calls exhausted the cap. Of {stats['entries']:,} complete requested-bucket entries, {stats['duplicates']:,} were repeats ({stats['duplicates']/stats['entries']:.2%}). Cost across all twelve racks was {stats['input_tokens']:,} input and {stats['generated_tokens']:,} generated tokens in {stats['seconds']:.2f} seconds.",'',
         '| Length | Qwen split | Qwen combined | Gemma | Solver |','|---:|---:|---:|---:|---:|']
    for n in range(2,10):
        vals=[sum(x['valid'] for x in words_by_length if x['group']!='reference' and x['length']==n and x['system']==name) for name in ('qwen_split','qwen_combined','gemma','solver')]
        md.append('| '+' | '.join(map(str,[n,*vals]))+' |')
    r=paired[0]
    md+=['','## Reference rack separately','',
         f"On {r['rack']} ({r['feasible']:,} feasible words), Qwen split scored {r['qwen_split']}, combined non-thinking Qwen {r['qwen_combined']}, Gemma {r['gemma']} and seed-11 beam-50 {r['solver']}. Astra’s pasted arrays were independently graded at {r['astra']}; 94 seconds was user-reported. Split Qwen completed {r['completed_calls']}/8 calls, scored at {r['recall']:.2%} recall and {r['precision']:.2%} precision, repeated {r['duplicates']}/{r['entries']} entries and used {r['input_tokens']} input plus {r['generated_tokens']} generated tokens in {r['seconds']:.2f} seconds.",'',
         'Each rack received eight independent calls and up to eight per-call allowances. This also repeats the prompt eight times. The archived non-thinking combined-prompt Qwen benchmark inherited temperature 0.6 and top-p 0.95; the split benchmark uses 0.7 and 0.8. Differences therefore include sampling settings and budget as well as prompt structure. Gemma used the original combined prompt. The solver result uses all archived seed-11 beam-50 candidates. Only Qwen split was run in this experiment.','',
         'Call completion requires a natural stop and one valid JSON object with the requested key. A single Markdown fence is allowed and separately flagged. Partial calls retain recoverable points, including at the generation cap. A completed empty bucket earns zero. A whole rack requires eight complete calls. Rack recall uses its archived feasible-word count, and precision uses charged requested-bucket submissions. per-candidate flags and reconstructed final text are in audit files.']
    (out/'report.md').write_text('\n'.join(md)+'\n',encoding='utf8')
    (out/'reproduce.txt').write_text('From the repository root with the frozen Ollama model available on localhost:\n.\\.venv\\Scripts\\python.exe tools/qwen_length_pilot.py --output build/qwen-length-pilot-replay\nUse the same output folder to resume; saved requests are not resent.\n')
    src=out/'source';src.mkdir(exist_ok=True)
    for name in ('qwen_length_pilot','qwen_length_report','qwen_single_length','anagram_grader','local_anagram_pilot','qwen_repetition','local_anagram_report'):
        shutil.copy2(Path('tools')/(name+'.py'),src/(name+'.py'))
    save(out/'artifact-hashes.json',{str(p.relative_to(out)):digest(p) for p in out.rglob('*') if p.is_file() and p.name!='artifact-hashes.json'})


def evaluate_schema(text,n):
    import json,re
    from anagram_grader import Object
    t=text.strip()
    fence=re.fullmatch(r'`{3}(?:json)?\s*\n(.*?)\n`{3}',t,re.I|re.S)
    try: obj=json.loads(fence[1] if fence else t,object_pairs_hook=Object)
    except ValueError:return False
    return isinstance(obj,Object) and len(obj)==1 and obj[0][0]==str(n) and type(obj[0][1]) is list and all(isinstance(v,str) for v in obj[0][1])
