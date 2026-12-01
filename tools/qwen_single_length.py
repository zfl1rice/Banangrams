"""One independent Qwen request for each length on the six frozen practice racks."""
import argparse
import json
import re
from pathlib import Path

from anagram_grader import LEX, Object, grade
from local_anagram_report import summarize_raw, table
from qwen_repetition import OUT as PREVIOUS, MODEL, PROMPT, OPTIONS, REC, collect, fixed, http, read, save, warm

OUT=Path('build/qwen-single-length')
TEMPLATE=(PROMPT.replace('of lengths 2 through 9','of exactly {length} letters')
          .replace('per length','for this length').replace('leave a length empty','return an empty array')
          .replace('keys "2" through "9". Each value should be','the single key "{length}". Its value should be'))


def evaluate(path,rack,n,lex):
    text,stats=summarize_raw(path,MODEL)
    assert stats['thinking_chars']==0
    audit=grade(text,rack['letters'],lex,stats['stop']!='stop')
    stripped=text.strip()
    fenced=re.fullmatch(r'`{3}(?:json)?\s*\n(.*?)\n`{3}',stripped,re.I|re.S)
    try: obj=json.loads(fenced[1] if fenced else stripped,object_pairs_hook=Object)
    except ValueError:obj=None
    complete=(isinstance(obj,Object) and len(obj)==1 and obj[0][0]==str(n) and type(obj[0][1]) is list
              and all(isinstance(x,str) for x in obj[0][1]) and stats['stop']=='stop')
    rows=[a for a in audit['audit'] if a['bucket']==str(n)]
    return dict(rack=rack['letters'],length=n,valid=sum(a['valid'] for a in rows),entries=len(rows),
                duplicates=sum(a['duplicate'] for a in rows),complete=complete,**stats)


def run(out):
    out.mkdir(parents=True,exist_ok=True)
    previous=read(PREVIOUS/'plan.json')
    opts=dict(OPTIONS,**REC)
    racks=previous['racks']
    fixed(out/'plan.json',dict(model=MODEL,digest=previous['digest'],racks=racks,options=opts,prompt=TEMPLATE,think=False))
    warm(out,opts['num_ctx'])
    try:
        for r in racks:
            for n in range(2,10):
                path=out/f"{r['id']}-{n}.jsonl"
                if not path.exists():
                    collect(path,MODEL,r,opts,qwen_thinking=False,prompt=TEMPLATE.format(length=n,rack_letters=' '.join(r['letters'])))
            print('Finished',r['letters'],flush=True)
    finally:http('/api/generate',dict(model=MODEL,prompt='',keep_alive=0,stream=False))
    lex=set(LEX.read_text().upper().splitlines())
    rows=[];paired=[]
    for r in racks:
        group=[evaluate(out/f"{r['id']}-{n}.jsonl",r,n,lex) for n in range(2,10)]
        rows+=group
        p=PREVIOUS/f"recommended-{opts['seed']}-{r['id']}.jsonl"
        text,stats=summarize_raw(p,MODEL)
        a=grade(text,r['letters'],lex,stats['stop']!='stop')
        paired.append(dict(rack=r['letters'],old_valid=a['score'],split_valid=sum(x['valid'] for x in group),
            old_tokens=stats['generated_tokens'],split_tokens=sum(x['generated_tokens'] for x in group),
            old_seconds=stats['elapsed'],split_seconds=sum(x['elapsed'] for x in group),
            old_completed=a['status']=='completed',split_completed=sum(x['complete'] for x in group),
            length_stops=sum(x['stop']=='length' for x in group)))
    table(out/'calls.csv',rows);table(out/'paired.csv',paired)
    print(paired)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=OUT);run(p.parse_args().output)
