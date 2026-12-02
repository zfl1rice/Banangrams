"""Grade an anagram JSON answer, including recoverable complete strings."""
import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import re

LEX = Path(__file__).resolve().parents[1]/'data/lexicon/words.txt'
KEYS = tuple(map(str,range(2,10)))


class Object(list):
    """Preserve repeated JSON keys for ordering and schema checks."""


def buckets(text):
    decoder=json.JSONDecoder(object_pairs_hook=Object)
    try:
        obj=decoder.decode(text)
    except ValueError:
        obj=None
    if isinstance(obj,Object):
        keys=[k for k,_ in obj]
        ok=sorted(keys)==list(KEYS)
        rows=[]
        for k,v in obj:
            if k in KEYS and type(v) is list:
                rows.extend((k,item) for item in v)
                ok=ok and all(isinstance(item,str) for item in v)
            else:
                ok=False
        return rows,ok
    # Salvage explicit bucket arrays, accepting only complete JSON values.
    # Tokenize strings atomically so quoted text cannot introduce a fake key.
    rows=[]
    quoted=r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*' '''
    quoted=quoted.strip()
    header=r'''(?:"([2-9])"|'([2-9])'|(?<!\w)([2-9]))\s*:\s*\['''
    tokens=re.compile(header+'|'+quoted)
    i=0
    while match:=tokens.search(text,i):
        i=match.end()
        key=next((g for g in match.groups() if g is not None),None)
        if not key:continue
        while i<len(text):
            i+=len(text[i:])-len(text[i:].lstrip())
            # A new explicit bucket after a missing closing bracket is a key.
            if re.match(header,text[i:]):break
            try:
                if text[i:i+1]=="'":
                    token=re.match(quoted,text[i:])
                    if not token:break
                    item=ast.literal_eval(token[0]);end=i+token.end()
                else:
                    bare=re.match(r'([A-Za-z]+)\s*(?=[,\]])',text[i:])
                    if bare and bare[1] not in ('null','true','false'):
                        item=bare[1];end=i+bare.end()
                    else:item,end=decoder.raw_decode(text,i)
            except (ValueError,SyntaxError):break
            i=end
            i+=len(text[i:])-len(text[i:].lstrip())
            if i<len(text) and text[i] not in ',]':break
            rows.append((key,item))
            if text[i:i+1]!=',':break
            i+=1
    return rows,False


def parse_answer(text):
    fence=re.fullmatch(r'`{3}(?:json)?[ \t]*\r?\n(.*?)\r?\n`{3}',text.strip(),re.I|re.S)
    entries,ok=buckets(fence[1] if fence else text)
    return entries,ok,bool(fence)


def grade(text,rack,lex,interrupted=False):
    entries,ok,fenced=parse_answer(text)
    available=Counter(rack)
    seen={k:{} for k in KEYS}
    accepted=set()
    audit=[]
    for k,raw in entries:
        word=raw.strip().upper() if isinstance(raw,str) else None
        ident=('str',word) if word is not None else ('invalid',json.dumps(raw,sort_keys=True))
        duplicate=ident in seen[k]
        ordinal=seen[k].setdefault(ident,len(seen[k])+1)
        excess=ordinal>50
        slot=not duplicate and not excess
        wrong=word is None or len(word)!=int(k)
        inventory=word is None or not Counter(word)<=available
        absent=word not in lex
        hit=slot and not (wrong or inventory or absent)
        if hit:accepted.add(word)
        audit.append(dict(bucket=k,raw=raw,word=word,distinct_ordinal=ordinal,duplicate=duplicate,excess=excess,wrong_length=wrong,
                          inventory_error=inventory,lexicon_absent=absent,slot=slot,valid=hit))
    status='completed' if ok and not interrupted else 'partial' if entries or text.strip() else 'failed'
    return dict(status=status,complete_json_schema=ok,markdown_fence=fenced,score=len(accepted),submissions=sum(r['slot'] for r in audit),words=sorted(accepted),audit=audit)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('file',type=Path);p.add_argument('--rack',required=True);p.add_argument('--audit',type=Path)
    p.add_argument('--truncated',action='store_true')
    a=p.parse_args()
    rack=''.join(a.rack.upper().split())
    if not re.fullmatch('[A-Z]+',rack):p.error('Rack must contain letters A-Z.')
    result=grade(a.file.read_text(encoding='utf-8-sig'),rack,set(LEX.read_text().upper().splitlines()),a.truncated)
    if a.audit:a.audit.write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps({k:result[k] for k in ('status','score','submissions')}))
