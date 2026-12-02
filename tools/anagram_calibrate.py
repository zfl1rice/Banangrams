"""Practice-only calibration, frozen settings and one-shot local anagram rerun."""
import argparse
from collections import defaultdict
import csv
import gzip
import json
import math
from pathlib import Path
import shutil
import string
import subprocess

from anagram_grader import parse_answer
from local_anagram_pilot import OUT as OLD, LOCAL_MODELS, OPTIONS, PROMPT, collect, digest, http, read, save
from local_anagram_report import summarize_raw, table

OUT=Path('build/local-anagram-calibration')
TRAIN=Path('build/stage2a-single/data/racks.jsonl')
COUNTS=Path('build/stage2a-rack-coverage-2-9/audit/rack-answer-counts.csv.gz')
CAP=32768


def fixed(path,data):
    if path.exists():assert read(path)==data,path
    else:save(path,data)


def select(out):
    scored=read(OLD/'selection.json')['racks']
    ids={r['id'] for r in scored}
    counts=defaultdict(dict)
    with gzip.open(COUNTS,'rt') as f:
        for r in csv.DictReader(f):
            if r['split']=='training':counts[r['rack_id']][r['length']]=int(r['answers'])
    pool=[]
    with TRAIN.open() as f:
        for line in f:
            r=json.loads(line)
            if r['split']=='train':
                rid=r['rack_id'];b=counts[rid]
                assert len(b)==8
                if rid not in ids and sum(b.values()):
                    pool.append(dict(id=rid,letters=''.join(c*n for c,n in zip(string.ascii_uppercase,r['rack'])),size=sum(r['rack']),by_length=b,feasible=sum(b.values())))
    chosen=[]
    for lo,hi in ((6,9),(10,15),(21,21)):
        group=sorted((r for r in pool if lo<=r['size']<=hi),key=lambda r:(r['feasible'],r['id']))
        for q in (.25,.75):
            i=math.floor(q*(len(group)-1))
            chosen.append(dict(group[i],quantile=q,index=i,pool_size=len(group)))
    fixed(out/'selection.json',dict(rule='positive training racks only, ascending feasible total then rack ID, floor(q*(N-1)); q=.25,.75 within size group',practice=chosen,scored=scored,sha256={str(p):digest(p) for p in [TRAIN,COUNTS,OLD/'selection.json']}))
    return chosen,scored


def gpu():
    return subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.total,memory.used,memory.free','--format=csv,noheader,nounits'],text=True).strip()


def context(cap,prompt=256):
    # The installed runner rounds small contexts up to at least 2,048.
    return max(2048,256*math.ceil((cap+prompt+256)/256))


def warm(out,model,cap,ctx):
    before=gpu()
    for batch in (512,64,1):
        options=dict(OPTIONS,num_ctx=ctx,num_predict=cap,num_batch=batch)
        req=dict(model=model,messages=[dict(role='user',content='Reply OK.')],options=dict(options,num_predict=8),stream=False,keep_alive='30m')
        if model.startswith('qwen'):req['think']=True
        try:
            http('/api/chat',req)
            ps=http('/api/ps')['models']
            assert len(ps)==1 and ps[0]['model']==model
            assert ps[0]['digest']==read(OLD/'config.json')['models'][model]['digest']
            if ps[0]['context_length']!=ctx:raise RuntimeError(f"requested context {ctx}, actual {ps[0]['context_length']}")
            good=ps[0]['size_vram']==ps[0]['size']
            record=dict(gpu_before=before,gpu_warm=gpu(),residency=ps[0],options=options)
            save(out/f"load-{model.split(':')[0]}-{cap}-{ctx}-{batch}.json",record)
            if good:return options,record
        except (RuntimeError,MemoryError) as e:
            save(out/f"load-error-{model.split(':')[0]}-{cap}-{ctx}-{batch}.json",dict(error=str(e),gpu=gpu()))
            if batch==1:raise
        http('/api/generate',dict(model=model,prompt='',keep_alive=0,stream=False))
    raise RuntimeError(f'Full GPU residency unavailable at context {ctx} after batch sizes 512,64,1')


def one(out,model,r,phase,opt,res,timeout):
    name=model.split(':')[0]
    tag=f"{phase}-{name}-{opt['num_predict']}-{r['id']}"
    if (out/(tag+'.json')).exists():
        return read(out/(tag+'.json'))['metrics']
    path=out/(tag+'.jsonl')
    if not path.exists():collect(path,model,r,opt,timeout)
    answer,meta=summarize_raw(path,model)
    chunks=[]
    for line in path.read_text(encoding='utf8').splitlines():
        try:chunk=json.loads(line).get('chunk')
        except ValueError:break
        if chunk:chunks.append(chunk)
    last=chunks[-1] if chunks else {}
    thinking=''.join(c.get('message',{}).get('thinking','') for c in chunks)
    entries,ok,fence=parse_answer(answer)
    if meta['error']:
        outcome='timeout' if 'timeout' in meta['error'].lower() else 'transport/context error'
    elif meta['stop']=='length':outcome='length truncation'
    elif meta['stop']=='stop' and (ok or entries):outcome='natural completion' if ok else 'natural stop with recoverable malformed answer'
    else:outcome='natural stop without recoverable answer'
    info=dict(phase=phase,model=model,rack=r['letters'],id=r['id'],cap=opt['num_predict'],context=opt['num_ctx'],batch=opt['num_batch'],
              timeout=timeout,outcome=outcome,adequate=outcome.startswith(('natural completion','natural stop with recoverable')),
              schema_complete=ok,markdown_fence=fence,answer_chars=len(answer),reasoning_chars=len(thinking),
              gpu_vram_bytes=res['residency']['size_vram'],gpu_after=gpu(),**meta,
              eval_duration_ns=last.get('eval_duration'),prompt_duration_ns=last.get('prompt_eval_duration'),total_duration_ns=last.get('total_duration'),
              reasoning_tokens=last.get('thinking_count'),answer_tokens=last.get('content_count'))
    save(out/(tag+'.json'),dict(metrics=info,reasoning=thinking,answer=answer))
    print(model,phase,opt['num_predict'],r['letters'],outcome,meta['generated_tokens'],flush=True)
    return info


def calibrate(out,model,racks):
    cap=4096;pending=racks;done={};attempts=[];slowest=100.
    while True:
        ctx=8192 if cap==4096 else context(cap)
        opt,res=warm(out,model,cap,ctx)
        timeout=max(1200,math.ceil(3*cap/slowest))
        for r in pending:
            a=one(out,model,r,'practice',opt,res,timeout);attempts.append(a)
            if a['adequate']:done[r['id']]=a
            if a['generated_tokens'] and a['elapsed']:
                slowest=min(slowest,a['generated_tokens']/a['elapsed'])
            if a['outcome']=='length truncation' and cap==CAP:
                return dict(blocked=f"Length stop at operational ceiling on {r['letters']}; {a['answer_chars']} answer characters; {a['reasoning_chars']} reasoning characters.")
            if a['outcome']=='timeout':
                a=one(out,model,r,'timeout-recovery',opt,res,timeout*2);attempts.append(a)
                if a['adequate']:done[r['id']]=a
            if not a['adequate'] and a['outcome']!='length truncation':
                return dict(blocked=f"{a['outcome']} on {r['letters']} at {cap}: {a['error']}")
        pending=[r for r in racks if r['id'] not in done]
        if pending:
            cap=min(2*cap,CAP)
            continue
        largest=max(a['generated_tokens'] for a in attempts if a['adequate'])
        final=math.ceil(largest*1.25)
        if final>CAP:return dict(blocked=f'25% headroom on {largest} exceeds {CAP}')
        finalctx=context(final,max(256,max(a['input_tokens'] for a in done.values())))
        opt,res=warm(out,model,final,finalctx)
        timeout=max(1200,math.ceil(3*final/slowest))
        confirmation=[one(out,model,r,'confirm',opt,res,timeout) for r in racks]
        if all(a['adequate'] for a in confirmation):
            return dict(options=opt,timeout=timeout,largest_practice_generation=largest,confirmed=6,thinking=model.startswith('qwen'))
        return dict(blocked='Derived settings failed confirmation',failed=[(a['rack'],a['outcome'],a['cap']) for a in confirmation if not a['adequate']])


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    practice,scored=select(out)
    expected=read(OLD/'config.json')
    assert PROMPT==expected['prompt']
    for m in LOCAL_MODELS:
        assert next(x for x in http('/api/tags')['models'] if x['name']==m)['digest']==expected['models'][m]['digest']
    fixed(out/'plan.json',dict(base=expected,policy='practice 4096/8192 then double truncated racks only to 32768, context ceil256(cap+512), derive ceil(1.25*largest natural recoverable generation), confirm six before scoring, stop model on failed confirmation',gpu=gpu().split(',')[0],practice_choices='selection.json',ollama_version=http('/api/version')))
    results={}
    for model in LOCAL_MODELS:
        file=out/f"calibration-{model.split(':')[0]}.json"
        if not file.exists():
            try:outcome=calibrate(out,model,practice)
            except RuntimeError as e:outcome=dict(blocked=str(e))
            finally:http('/api/generate',dict(model=model,prompt='',keep_alive=0,stream=False))
            save(file,outcome)
        results[model]=read(file)
    fixed(out/'frozen.json',results)
    attempts=[read(p)['metrics'] for p in sorted(out.glob('*.json')) if p.name.startswith(('practice-','confirm-','timeout-recovery-'))]
    table(out/'calibration.csv',attempts)
    (out/'calibration-report.md').write_text('Practice and confirmation attempts are recorded in calibration.csv. Frozen decisions before scored inference:\n\n'+json.dumps(results,indent=2),encoding='utf8')
    for model,result in results.items():
        if 'blocked' in result:continue
        opt=result['options']
        opt,res=warm(out,model,opt['num_predict'],opt['num_ctx'])
        assert opt==result['options']
        try:
            for r in scored:one(out,model,r,'scored',opt,res,result['timeout'])
        finally:http('/api/generate',dict(model=model,prompt='',keep_alive=0,stream=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT)
    run(p.parse_args().output)
