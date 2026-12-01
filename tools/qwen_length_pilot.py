"""Practice-gated Qwen single-length rerun on the frozen 13 racks."""
import argparse
import csv
from itertools import groupby
import json
from pathlib import Path

from qwen_single_length import OUT as PRACTICE,TEMPLATE,MODEL,LEX,collect,evaluate,fixed,grade,http,read,save,summarize_raw,table,warm
from local_anagram_pilot import OUT as PILOT,digest

OUT=Path('build/qwen-length-pilot')


def prompt(r,n):
    return TEMPLATE.format(length=n,rack_letters=' '.join(r['letters']))


def issue(out,name,r,n,opts):
    p=out/(name+'.jsonl')
    if not p.exists():collect(p,MODEL,r,opts,timeout=1200,qwen_thinking=False,prompt=prompt(r,n))
    return p


def inspect(p,r,n,opts,lex):
    with p.open() as f:
        req=json.loads(next(f))['request']
        assert req['model']==MODEL and req['think'] is False and req['options']==opts
        assert req['messages']==[dict(role='user',content=prompt(r,n))]
        parts=[c['message']['content'] for e in map(json.loads,f) if (c:=e.get('chunk')) and c['message']['content']]
    text,meta=summarize_raw(p,MODEL)
    assert text==''.join(parts)
    curve=[]
    for f in (.75,.875,1):
        a=grade(''.join(parts[:round(f*len(parts))]),r['letters'],lex,True)
        entries=[v for v in a['audit'] if v['bucket']==str(n)]
        curve.append(dict(fraction=f,estimated_token=round((meta['generated_tokens'] or 0)*f),entries=len(entries),
            distinct=sum(not e['duplicate'] for e in entries),charged=sum(e['slot'] for e in entries),
            valid=sum(e['valid'] for e in entries),duplicates=sum(e['duplicate'] for e in entries)))
    cnt=[c['distinct'] for c in curve]
    info=evaluate(p,r,n,lex)
    info.update(curve=curve,late_discovery=cnt[0]<cnt[1]<cnt[2],longest_identical_run=max((sum(1 for _ in g) for _,g in groupby(entries,key=lambda e:e['word'])),default=0))
    return info,text,{v['word'] for v in entries if v['valid']},{v['word'] for v in entries}


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    prior=read(PRACTICE/'plan.json');opts=prior['options'];assert TEMPLATE==prior['prompt']
    ids=read(PILOT/'artifact-hashes.json')
    assert digest(PILOT/'selection.json')==ids['selection.json']
    racks=read(PILOT/'selection.json')['racks']
    fixed(out/'plan.json',dict(digest=prior['digest'],model=MODEL,practice_plan_sha256=digest(PRACTICE/'plan.json'),
        options=opts,prompt=TEMPLATE,racks=racks,think=False,timeout=1200,
        trigger='length stop, distinct at 75% < at 87.5% < at 100%, and final distinct < 50',
        adopt='one or more extended natural stops, positive aggregate capped score gain, and every extended run naturally stops or has late discovery in both eighths'))
    lex=set(LEX.read_text().upper().splitlines())
    assert digest(LEX)==read(PILOT/'selection.json')['input_hashes'][str(LEX)]
    archive=list(csv.DictReader((PRACTICE/'calls.csv').open()))
    truncated=[row for row in archive if row['stop']=='length']
    assert len(archive)==48 and len(truncated)==3
    audit=[];flagged=[]
    for row in truncated:
        r=next(r for r in prior['racks'] if r['letters']==row['rack']);n=int(row['length'])
        result,_,_,_=inspect(PRACTICE/f"{r['id']}-{n}.jsonl",r,n,opts,lex)
        assert result['stop']=='length' and result['valid']==int(row['valid'])
        flag=result['late_discovery'] and result['curve'][-1]['distinct']<50
        if flag:flagged.append((r,n))
        audit.append(dict(**result,flagged=flag))
    fixed(out/'truncations.json',audit)
    table(out/'truncations.csv',[dict(rack=a['rack'],length=a['length'],stop=a['stop'],flagged=a['flagged'],**point) for a in audit for point in a['curve']])
    pairs=[]
    if flagged:
        warm(out,8704)
        try:
            for r,n in flagged:
                both=[]
                for cap in (4096,8192):
                    o=dict(opts,num_ctx=8704,num_predict=cap)
                    path=issue(out,f"extension-{r['id']}-{n}-{cap}",r,n,o)
                    both.append(inspect(path,r,n,o,lex))
                (a,x,av,ap),(b,y,bv,bp)=both
                pairs.append(dict(control=a,extended=b,prefix_equal=y.startswith(x),valid_gain=sorted(bv-av),valid_loss=sorted(av-bv),
                                  distinct_gain=sorted(bp-ap),distinct_loss=sorted(ap-bp)))
        finally:http('/api/generate',dict(model=MODEL,prompt='',keep_alive=0,stream=False))
    fixed(out/'extension.json',pairs)
    adopt=any(p['extended']['stop']=='stop' for p in pairs) and sum(p['extended']['valid']-p['control']['valid'] for p in pairs)>0 and all(p['extended']['stop']=='stop' or p['extended']['late_discovery'] for p in pairs)
    frozen=dict(opts,num_ctx=8704,num_predict=8192) if adopt else opts
    fixed(out/'frozen.json',dict(options=frozen,eligible_extensions=len(flagged),adopted=adopt))
    warm(out,frozen['num_ctx'])
    try:
        for r in racks:
            for n in range(2,10):issue(out,f"scored-{r['id']}-{n}",r,n,frozen)
            print('finished',r['letters'],flush=True)
    finally:http('/api/generate',dict(model=MODEL,prompt='',keep_alive=0,stream=False))
    from qwen_length_report import report
    report(out)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT);run(p.parse_args().output)
