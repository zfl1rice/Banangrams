"""Paired seed-by-rack Qwen sampling comparison. No dictionary used for collection."""
import argparse
from pathlib import Path
from local_anagram_pilot import OPTIONS,PROMPT,collect,http,save,read,digest
from anagram_calibrate import OUT as CAL
from anagram_calibrate import fixed

OUT=Path('build/qwen-repetition-practice')
OLD=Path('build/local-anagram-nothink')
MODEL='qwen3:8b'
SEEDS=(2026113001,11,33)
REC=dict(temperature=.7,top_p=.8,top_k=20,min_p=0)
SOURCES=['https://huggingface.co/Qwen/Qwen3-8B#best-practices','https://docs.ollama.com/modelfile','https://docs.ollama.com/capabilities/thinking']


def run(out):
    out.mkdir(exist_ok=True,parents=True)
    racks=read(CAL/'selection.json')['practice']
    benchmark=read(CAL/'selection.json')['scored']
    assert len(racks)==6 and not ({r['id'] for r in racks}&{r['id'] for r in benchmark})
    prev=read(OLD/'config.json')
    assert prev['options']==OPTIONS and prev['prompt']==PROMPT and prev['think'] is False
    metadata=http('/api/show',dict(model=MODEL))
    digest_id=next(x for x in http('/api/tags')['models'] if x['name']==MODEL)['digest']
    assert digest_id==prev['residency'][0]['digest']
    fixed(out/'metadata.json',metadata)
    fixed(out/'plan.json',dict(version=http('/api/version'),model=MODEL,digest=digest_id,racks=racks,seeds=list(SEEDS),
        prompt=PROMPT,thinking=False,base=OPTIONS,arms={'current':{},'recommended':REC},sources=SOURCES,
        budget_rule='Any recommended length stop with additional distinct bucket-word pairs in both last eighths of its generated output triggers the larger-budget comparison. Otherwise stop if nearly all late entries are repeats and discovery stalls.',
        budget_seed=SEEDS[0],budget_context=8704,budget_caps=[4096,8192],repetition_onset='first occurrence of a run of three identical consecutive bucket-word pairs; first duplicate also recorded'))
    warm(out,8192)
    try:
        for i,r in enumerate(racks):
            for j,seed in enumerate(SEEDS):
                for arm in (('current','recommended') if (i+j)%2==0 else ('recommended','current')):
                    opts=dict(OPTIONS,seed=seed)
                    if arm=='recommended':opts.update(REC)
                    path=out/f"{arm}-{seed}-{r['id']}.jsonl"
                    if not path.exists():collect(path,MODEL,r,opts,qwen_thinking=False)
            print('complete rack',r['letters'],flush=True)
    finally:http('/api/generate',dict(model=MODEL,prompt='',keep_alive=0,stream=False))


def warm(out,ctx):
    http('/api/chat',dict(model=MODEL,messages=[dict(role='user',content='Reply OK.')],think=False,stream=False,
                          options=dict(num_ctx=ctx,num_predict=8),keep_alive='30m'))
    ps=http('/api/ps')['models']
    assert len(ps)==1 and ps[0]['context_length']==ctx and ps[0]['size']==ps[0]['size_vram'] and ps[0]['digest']==read(out/'plan.json')['digest']
    save(out/f'residency-{ctx}.json',ps)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=OUT)
    run(parser.parse_args().output)

