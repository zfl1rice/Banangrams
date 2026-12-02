"""Frozen local anagram comparison on 100 additional stratified racks."""
import argparse
from collections import Counter
import csv
import random
import string
from pathlib import Path

from local_anagram_pilot import BEAMS,FRESH,OUT as PILOT,LEX,KEYS,baseline,collect,digest,http,read,save
from anagram_calibrate import OUT as CAL,fixed
from qwen_length_pilot import OUT as SPLIT
from qwen_single_length import TEMPLATE
from local_anagram_pilot import PROMPT

OUT=Path('build/local-anagram-100')
SEED=2026113007


def setup(out):
    out.mkdir(parents=True,exist_ok=True)
    inputs={}
    def archived(folder,name):
        path=folder/name
        checksum=digest(path)
        assert checksum==read(folder/'artifact-hashes.json')[name],path
        inputs[str(path)]=checksum
        return path
    racks_file=archived(FRESH,'racks.jsonl')
    feas_file=archived(FRESH,'feasibility.csv')
    inputs[str(LEX)]=digest(LEX)
    assert inputs[str(LEX)]==read(FRESH/'inputs.json')[str(LEX.relative_to(Path.cwd()))]
    old=read(archived(PILOT,'selection.json'))['racks']
    practice=read(archived(CAL,'selection.json'))['practice']
    excluded={r['id'] for r in old+practice}
    assert len(excluded)==19
    with feas_file.open() as f:
        answers={(r['rack_id'],r['length']):int(r['answers']) for r in csv.DictReader(f) if r['split']=='fresh'}
    import json
    pool=[]
    with racks_file.open() as f:
        for r in map(json.loads,f):
            rid=r['rack_id']
            a={k:answers[rid,k] for k in KEYS}
            if rid not in excluded and sum(a.values()):
                pool.append(dict(id=rid,size=r['size'],letters=''.join(c*n for c,n in zip(string.ascii_uppercase,r['rack'])),by_length=a,feasible=sum(a.values())))
    chosen=[];bounds=[]
    rng=random.Random(SEED)
    for lo,hi,counts in [(6,9,(7,6,7)),(10,15,(7,6,7)),(21,21,(20,20,20))]:
        group=f'{lo}-{hi}' if lo!=hi else '21'
        bucket=sorted((r for r in pool if lo<=r['size']<=hi),key=lambda r:(r['feasible'],r['id']))
        for j,(level,count) in enumerate(zip(('low','middle','high'),counts)):
            start=len(bucket)*j//3;end=len(bucket)*(j+1)//3
            third=bucket[start:end]
            bounds.append(dict(group=group,third=level,start=start,end_exclusive=end,eligible=len(bucket),first=third[0]['id'],last=third[-1]['id'],min_answers=third[0]['feasible'],max_answers=third[-1]['feasible'],draw=count))
            chosen.extend(dict(r,group=group,third=level) for r in rng.sample(third,count))
    assert len({r['id'] for r in chosen})==len(chosen)==100
    fixed(out/'selection.json',dict(seed=SEED,excluded_ids=sorted(excluded),rule='Positive-answer racks; ascending (feasible,id); floor(j*N/3) boundaries after exclusions; Python random.sample without replacement.',bounds=bounds,racks=chosen))
    q=read(archived(SPLIT,'plan.json'));qopt=read(archived(SPLIT,'frozen.json'))['options']
    g=read(archived(CAL,'plan.json'))['base'];gopt=read(archived(CAL,'frozen.json'))['gemma3:12b']
    assert q['prompt']==TEMPLATE and g['prompt']==PROMPT
    cfg={'qwen3:8b':dict(prompt=q['prompt'],options=qopt,timeout=q['timeout'],digest=q['digest'],requests=8,think=False),
         'gemma3:12b':dict(prompt=g['prompt'],options=gopt['options'],timeout=gopt['timeout'],digest=g['models']['gemma3:12b']['digest'],requests=1,think=None)}
    tags={v['name']:v['digest'] for v in http('/api/tags')['models']}
    for m,v in cfg.items():
        assert tags[m]==v['digest']
        show=http('/api/show',dict(model=m))
        v['parameters']=sorted(show['parameters'].splitlines())
        v['quantization']=show['details']['quantization_level']
    fixed(out/'plan.json',dict(models=cfg,bootstrap=dict(seed=2026113008,resamples=10000,unit='whole rack within size-group x third'),ollama=http('/api/version'),input_hashes=inputs,
          structure='one independent conversation per call; no retries or repairs; warmup excluded; score recoverable entries, all 100 racks; solver timing unavailable on matched single-rack protocol'))
    return chosen,cfg


def run(out):
    racks,cfg=setup(out)
    baseline(out,racks)
    # Every mechanically possible archived list must be present, including zero-answer lengths.
    for r in racks:
        g=read(out/f"solver-{r['id']}.json")
        lengths=Counter(int(e['bucket']) for e in g['audit'])
        assert set(lengths)==set(range(2,min(9,r['size'])+1)) and all(0<v<=50 for v in lengths.values())
    for model,s in cfg.items():
        options=s['options'];name=model.split(':')[0]
        warm=dict(model=model,messages=[dict(role='user',content='Reply OK.')],options=dict(options,num_predict=8),stream=False,keep_alive='30m')
        if s['think'] is not None:warm['think']=s['think']
        http('/api/chat',warm)
        ps=http('/api/ps')['models']
        assert len(ps)==1 and ps[0]['digest']==s['digest'] and ps[0]['size_vram']==ps[0]['size'] and ps[0]['context_length']==options['num_ctx']
        save(out/(name+'-residency.json'),ps)
        try:
            for i,r in enumerate(racks,1):
                for n in (range(2,10) if s['requests']==8 else ['all']):
                    path=out/f"{name}-{r['id']}-{n}.jsonl"
                    if not path.exists():
                        collect(path,model,r,options,s['timeout'],qwen_thinking=False,prompt=s['prompt'].format(rack_letters=' '.join(r['letters']),length=n))
                if i%5==0:print(name,i,'/ 100',flush=True)
        finally:http('/api/generate',dict(model=model,prompt='',keep_alive=0,stream=False))
    from anagram_100_report import report
    report(out)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT);run(p.parse_args().output)
