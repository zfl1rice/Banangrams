"""Freeze a stratified rack pilot and collect exactly one local response per cell."""
import argparse
import csv
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import platform
import random
import string
import time

from anagram_grader import KEYS, LEX, grade
from llm_access import LOCAL_MODELS

OUT=Path('build/local-anagram-pilot')
FRESH=Path('build/stage2a-fresh-5000/benchmark')
BEAMS=Path('build/stage2a-all-words/benchmark')
REFERENCE='CCDEEGGHLNOOQRRRSTTUV'
SEED=2026113001
OPTIONS=dict(num_ctx=8192,num_predict=4096,seed=SEED)
PROMPT="""Find as many distinct English words of lengths 2 through 9 as you can form from this rack:

{rack_letters}

Every word starts with the full rack. Within a word, use each letter at most as many times as it appears. Ordinary English words and their inflected forms are allowed. Exclude proper nouns, abbreviations, standalone prefixes or suffixes, and words requiring hyphens or apostrophes.

You may submit up to 50 distinct candidates per length. Each distinct accepted word earns one point. You may leave a length empty or submit fewer than 50 words. Work without tools, code, web search, or dictionary lookup.

Return one JSON object with keys "2" through "9". Each value should be an array of uppercase words of that length, ordered most confident first. Return the complete answer in one message, with no commentary."""


def save(p,data):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2),encoding='utf8')
    tmp.replace(p)


def read(p):return json.loads(p.read_text(encoding='utf8'))


def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def choose(out):
    hashes=read(FRESH/'artifact-hashes.json')
    for name in ('racks.jsonl','feasibility.csv'):assert digest(FRESH/name)==hashes[name]
    assert digest(LEX)==read(FRESH/'inputs.json')[str(LEX.relative_to(Path.cwd()))]
    with (FRESH/'feasibility.csv').open() as f:
        answers={(r['rack_id'],r['length']):int(r['answers']) for r in csv.DictReader(f) if r['split']=='fresh'}
    racks=[]
    for line in (FRESH/'racks.jsonl').read_text().splitlines():
        r=json.loads(line)
        a={k:answers[r['rack_id'],k] for k in KEYS}
        racks.append(dict(id=r['rack_id'],letters=''.join(c*n for c,n in zip(string.ascii_uppercase,r['rack'])),
                          size=r['size'],feasible=sum(a.values()),by_length=a))
    ref,=[r for r in racks if r['letters']==REFERENCE]
    selected=[dict(ref,group='reference',third='reference')]
    rng=random.Random(SEED);bounds=[]
    for lo,hi in ((6,9),(10,15),(21,21)):
        pool=sorted((r for r in racks if lo<=r['size']<=hi and r['feasible'] and r!=ref),key=lambda r:(r['feasible'],r['id']))
        for j,(tier,k) in enumerate(zip(('low','middle','high'),(1,2,1))):
            start=len(pool)*j//3;end=len(pool)*(j+1)//3
            part=pool[start:end]
            group=f'{lo}-{hi}'
            bounds.append(dict(group=group,third=tier,start_index=start,stop_index=end,total=len(pool),
                               first=[part[0]['feasible'],part[0]['id']],last=[part[-1]['feasible'],part[-1]['id']]))
            selected.extend(dict(r,group=group,third=tier) for r in rng.sample(part,k))
    manifest=dict(seed=SEED,tie_rule='ascending (feasible, rack_id), floor(j*N/3) rank cuts',bounds=bounds,racks=selected,
                  input_hashes={str(p):digest(p) for p in (FRESH/'racks.jsonl',FRESH/'feasibility.csv',LEX)})
    assert len(set(r['id'] for r in selected))==13
    if (out/'selection.json').exists():assert read(out/'selection.json')==manifest
    else:save(out/'selection.json',manifest)
    return selected


def baseline(out,racks):
    ids={r['id'] for r in racks}
    objs={rid:{k:[] for k in KEYS} for rid in ids}
    hashes=read(BEAMS/'cache-hashes.json')
    for k in KEYS:
        p=BEAMS/f'candidates-11-50-{k}.jsonl'
        assert digest(p)==hashes[p.name]
        with p.open() as f:
            for line in f:
                row=json.loads(line);rid,n=row['id'].split(':')
                if rid in ids:objs[rid][n]=[x[0] for x in row['beam']]
    lex=set(LEX.read_text().upper().splitlines())
    for rack in racks:
        r=grade(json.dumps(objs[rack['id']]),rack['letters'],lex)
        if rack['letters']==REFERENCE:assert (r['score'],rack['feasible'])==(255,2507)
        save(out/f"solver-{rack['id']}.json",r)


def http(path,payload=None):
    conn=HTTPConnection('127.0.0.1',11434,timeout=1200)
    try:
        conn.request('GET' if payload is None else 'POST',path,None if payload is None else json.dumps(payload),{'Content-Type':'application/json'})
        res=conn.getresponse()
        if res.status!=200:raise RuntimeError(f'{path} HTTP {res.status}')
        return json.loads(res.read())
    finally:conn.close()


def model_defaults(out):
    defaults={}
    for model in LOCAL_MODELS:
        info=http('/api/show',dict(model=model))
        defaults[model]={k:info.get(k) for k in ('parameters','capabilities','details','template')}
    if (out/'model-defaults.json').exists():assert read(out/'model-defaults.json')==defaults
    else:save(out/'model-defaults.json',defaults)


def collect(path,model,rack,options=None,timeout=1200,*,qwen_thinking=True,prompt=None):
    body=dict(model=model,messages=[dict(role='user',content=PROMPT.format(rack_letters=' '.join(rack['letters'])) if prompt is None else prompt)],
              stream=True,options=OPTIONS if options is None else options,keep_alive='30m')
    if model=='qwen3:8b':body['think']=qwen_thinking
    conn=HTTPConnection('127.0.0.1',11434,timeout=timeout)
    with path.open('x',encoding='utf8') as f:
        def record(event):
            f.write(json.dumps(event,separators=(',',':'))+'\n');f.flush()
        record(dict(request=body,started=time.time()))
        start=time.perf_counter()
        try:
            conn.request('POST','/api/chat',json.dumps(body),{'Content-Type':'application/json'})
            res=conn.getresponse()
            if res.status!=200:raise RuntimeError(f'HTTP {res.status}')
            for line in res:
                chunk=json.loads(line)
                record(dict(chunk=chunk))
                if chunk.get('done') or 'error' in chunk:break
                if time.perf_counter()-start>=timeout:raise TimeoutError()
            record(dict(elapsed=time.perf_counter()-start))
        except Exception as e:
            record(dict(elapsed=time.perf_counter()-start,error=type(e).__name__+': '+str(e)))
        finally:conn.close()


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    racks=choose(out)
    baseline(out,racks)
    tags={m['name']:m for m in http('/api/tags')['models']}
    model_defaults(out)
    config=dict(prompt=PROMPT,settings=OPTIONS,timeout_seconds=1200,version=http('/api/version'),python=platform.python_version(),
                models={m:tags[m] for m in LOCAL_MODELS},thinking={'qwen3:8b':True,'gemma3:12b':'normal'},seed11_archived_beam_width=50)
    if (out/'config.json').exists():assert read(out/'config.json')==config
    else:save(out/'config.json',config)
    for model in LOCAL_MODELS:
        prefix=model.split(':')[0]
        paths=[out/f"{prefix}-{r['id']}.jsonl" for r in racks]
        if all(p.exists() for p in paths):continue
        # A load-only request and one unscored neutral warm-up at the scored context length.
        http('/api/generate',dict(model=model,prompt='',options=OPTIONS,stream=False,keep_alive='30m'))
        warm=dict(model=model,messages=[dict(role='user',content='Reply OK.')],stream=False,options=dict(OPTIONS,num_predict=8),keep_alive='30m')
        if model=='qwen3:8b':warm['think']=True
        http('/api/chat',warm)
        ps=http('/api/ps')['models']
        assert len(ps)==1 and ps[0]['name']==model and ps[0]['context_length']==8192 and ps[0]['digest']==tags[model]['digest']
        save(out/f'{prefix}-residency.json',ps)
        try:
            for i,(rack,path) in enumerate(zip(racks,paths)):
                if path.exists():continue
                collect(path,model,rack)
                print(model,i+1,'/ 13',flush=True)
        finally:http('/api/generate',dict(model=model,prompt='',keep_alive=0,stream=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=OUT)
    run(p.parse_args().output)
