"""Grade the signed-off selections; recover witnesses for archived and expanded ceilings."""
import csv,json,time
from contextlib import ExitStack
from collections import Counter
import numpy as np
from pair_calibrate import FRESH,LEX,SEEDS,lines,read,save,digest
from pair_oracle import LexiconOracle
from triple_run import OUT,original,streams_for,beam_rows
from triple_oracle import RackOracle


def grade(words,rack,lex,limit,bonus):
    counts=Counter(''.join(words))
    tiles=sum(counts.values())
    assert len(words)<=limit
    valid=all(w in lex and 2<=len(w)<=9 for w in words) and all(n<=rack[ord(c)-65] for c,n in counts.items())
    attempt=bool(words) and tiles==sum(rack)
    clear=valid and attempt
    return dict(tiles=tiles if valid else 0,attempt=int(attempt),clear=int(clear),invalid=int(not valid),
                score=tiles+bonus*clear if valid else 0)


def main():
    marks=read(OUT/'selection-complete.json')
    for s in SEEDS:
        assert digest(OUT/f'plays-{s}.jsonl')==marks[str(s)]['sha256']
    assert digest(LEX)==read(original('config.json'))['lexicon_sha256']
    lex=set(LEX.read_text().splitlines())
    with original('per-rack.csv').open() as f:
        archived={(int(r['seed']),r['id']):r for r in csv.DictReader(f)}
    racks=list(lines(FRESH))
    with ExitStack() as stack:
        streams={s:streams_for(stack,s) for s in SEEDS}
        plays={s:lines(OUT/f'plays-{s}.jsonl') for s in SEEDS}
        scores=stack.enter_context((OUT/'per-rack.csv').open('x',newline=''))
        witness=stack.enter_context((OUT/'witnesses.jsonl').open('x'))
        t=time.perf_counter()
        idx=LexiconOracle(lex)
        lex_seconds=time.perf_counter()-t
        beam_seconds=0.
        for i,r in enumerate(racks):
            rid=r['rack_id']
            old=int(archived[11,rid]['lexicon'])
            rack=r['rack']
            t=time.perf_counter()
            mask=idx.full
            for j,n in enumerate(rack):
                mask &=idx.mask(j,n)
            inds=np.flatnonzero(np.unpackbits(np.frombuffer(mask.to_bytes(idx.bytes,'little'),dtype=np.uint8),bitorder='little'))
            lw=RackOracle(rack,(idx.words[k] for k in inds)).ceilings(old)
            lex_seconds+=time.perf_counter()-t
            record=dict(id=rid,lexicon=lw,beam={})
            for s in SEEDS:
                ref=archived[s,rid]
                assert old==int(ref['lexicon'])
                valid={w for w,_,_ in beam_rows(streams[s],r) if w in lex}
                t=time.perf_counter()
                bw=RackOracle(rack,sorted(valid)).ceilings(int(ref['beam']))
                beam_seconds+=time.perf_counter()-t
                record['beam'][s]=bw
                sel=next(plays[s])
                assert sel['id']==rid
                for method,play in sel['plays'].items():
                    words=play['words']
                    limit=2 if method.startswith('two') else 3
                    bonus=int(method[-1])
                    a=grade(words,rack,lex,limit,bonus)
                    beam=grade(bw[limit-2],rack,valid,limit,0)
                    full=grade(lw[limit-2],rack,lex,limit,0)
                    assert not beam['invalid'] and not full['invalid']
                    assert a['tiles']<=beam['tiles']<=full['tiles']<=min(limit*9,r['size'])
                    if method=='two0':
                        assert a['tiles']==int(ref['search']) and ' '.join(words)==ref['search_play']
                    row=dict(index=i,id=rid,seed=s,size=r['size'],method=method,words=' '.join(words),count=len(words),
                             repeated=int(len(set(words))<len(words)),p=play['p'],expected=play['expected'],**a,
                             beam=beam['tiles'],lexicon=full['tiles'],beam_clear=beam['clear'],lex_clear=full['clear'],
                             beam_score=beam['tiles']+bonus*beam['clear'],lex_score=full['tiles']+bonus*full['clear'])
                    if i==0 and s==11 and method=='two0':
                        writer=csv.DictWriter(scores,list(row))
                        writer.writeheader()
                    writer.writerow(row)
            print(json.dumps(record,separators=(',',':')),file=witness)
            if (i+1)%1000==0:print('graded',i+1,flush=True)
    save(OUT/'oracle-timing.json',dict(lexicon_seconds=lex_seconds,beam_seconds=beam_seconds))


if __name__=='__main__':
    main()
