"""Run paired dictionary-free shared-inventory rollouts using frozen beam inference."""
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass, field
import json
from pathlib import Path
from string import ascii_uppercase
import time

import torch
from frozen_anagram import configure,generate,load_pair,MANIFEST
from shared_play import candidates,packed,fits
from triple_run import CONFIG,FRESH,SEEDS,LENGTHS,OUT as ARCHIVE,original,streams_for,beam_rows,read,save,lines,digest
from triple_select import select

OUT=Path('build/residual-rack-rollout-v1')
PARENT=read(CONFIG.parents[1]/'docs/shared-tile-triples/artifact-hashes.json')
MODES=('A0','A3','B0','B3')


def letters(rack):
    return ''.join(c*n for c,n in zip(ascii_uppercase,rack,strict=True))


@dataclass
class State:
    rack: tuple
    pool: dict
    initial: frozenset
    rounds: list=field(default_factory=list)

    def commit(self,choice):
        words=choice['words']
        if not words:
            assert not self.pool
            return False
        used=Counter(''.join(words))
        assert all(w in self.pool for w in words)
        self.rack=tuple(n-used[c] for n,c in zip(self.rack,ascii_uppercase,strict=True))
        assert min(self.rack)>=0
        self.rounds.append(dict(words=words,p=choice['p'],expected=choice['expected'],
                                new=[w for w in words if w not in self.initial],remaining=letters(self.rack)))
        cap=packed(self.rack)
        self.pool={w:c for w,c in self.pool.items() if fits(cap,c.used)}
        return True


def extend_cache(pair,residuals,cache,cal,output,times):
    missing=sorted(residuals-cache.keys())
    for rack in missing:
        cache[rack]=[]
    for n in LENGTHS:
        active=[r for r in missing if sum(r)>=n]
        for start in range(0,len(active),32):
            batch=active[start:start+32]
            torch.cuda.synchronize()
            t=time.perf_counter()
            rows=generate(pair,batch,n,50)
            torch.cuda.synchronize()
            times['additional_generation_and_cnn_seconds']+=time.perf_counter()-t
            times['generated_length_lists']+=len(batch)
            for rack,row in zip(batch,rows,strict=True):
                cache[rack].extend(candidates(row['beam'],cal,packed(rack)))
                print(json.dumps(dict(rack=letters(rack),length=n,beam=row['beam']),separators=(',',':')),file=output)


def run_seed(seed,racks,cal):
    ref_file=ARCHIVE/f'plays-{seed}.jsonl'
    assert digest(ref_file)==PARENT[ref_file.name]
    refs=lines(ref_file)
    pair=load_pair(seed)
    cache={}
    times=dict(additional_generation_and_cnn_seconds=0.,generated_length_lists=0,selector_seconds=0.,refresh_requests={'B0':0,'B3':0})
    with ExitStack() as stack:
        streams=streams_for(stack,seed)
        raw=stack.enter_context((OUT/f'residual-beams-{seed}.jsonl').open('x'))
        out=stack.enter_context((OUT/f'trajectories-{seed}.jsonl').open('x'))
        for start in range(0,len(racks),256):
            group=racks[start:start+256]
            states=[]
            for r in group:
                rack=tuple(r['rack'])
                pool=candidates(beam_rows(streams,r),cal,packed(rack))
                choices=select(pool,packed(rack),r['size'])
                archived=next(refs)
                assert archived['id']==r['rack_id']
                lookup={c.word:c for c in pool}
                init=frozenset(lookup)
                by_mode={}
                for m in MODES:
                    key='three'+m[-1]
                    play=choices[key]
                    ref=archived['plays'][key]
                    assert tuple(ref['words'])==play['words'] and ref['expected']==play['expected'] and ref['p']==play['p']
                    state=State(rack,lookup,init)
                    state.commit(play)
                    by_mode[m]=state
                states.append(by_mode)
            pending=[(s,m) for row in states for m,s in row.items() if sum(s.rack)>=2 and s.rounds]
            while pending:
                residuals={s.rack for s,m in pending if m.startswith('B')}
                extend_cache(pair,residuals,cache,cal,raw,times)
                following=[]
                for state,m in pending:
                    if m.startswith('B'):
                        times['refresh_requests'][m]+=1
                        for c in cache[state.rack]:
                            state.pool.setdefault(c.word,c)
                    if not state.pool:continue
                    t=time.perf_counter()
                    pick=select(list(state.pool.values()),packed(state.rack),sum(state.rack))['three'+m[-1]]
                    times['selector_seconds']+=time.perf_counter()-t
                    if state.commit(pick) and sum(state.rack)>=2:
                        following.append((state,m))
                pending=following
            for r,by_mode in zip(group,states,strict=True):
                print(json.dumps(dict(id=r['rack_id'],modes={m:s.rounds for m,s in by_mode.items()}),separators=(',',':')),file=out)
            out.flush()
            if start%1024==0:print('seed',seed,'racks',start+len(group),flush=True)
        assert next(refs,None) is None and all(not f.readline() for f in streams.values())
    times.update(unique_refreshed_racks=len(cache),trajectory_sha256=digest(OUT/f'trajectories-{seed}.jsonl'),
                 residual_beams_sha256=digest(OUT/f'residual-beams-{seed}.jsonl'))
    return times


def main():
    OUT.mkdir(parents=True,exist_ok=False)
    old=read(original('config.json'))
    assert digest(FRESH)==old['fresh_racks_sha256'] and digest(MANIFEST)==old['checkpoints_sha256']
    assert digest(CONFIG/'stage2a-all-words-cache-hashes.json')==old['beam_hash_manifest_sha256']
    racks=list(lines(FRESH))
    assert len(racks)==len({r['rack_id'] for r in racks})==5000 and sum(r['size']==21 for r in racks)==3761
    cal=read(original('calibration.json'))
    save(OUT/'config.json',dict(parent='60782262928b4c38f1c6d3bd6feb22a73f18df04',seeds=SEEDS,modes=MODES,
         fresh_sha256=digest(FRESH),weights=read(MANIFEST),calibration_sha256=digest(original('calibration.json')),
         original_beam_manifest_sha256=old['beam_hash_manifest_sha256'],first_round_hashes={s:PARENT[f'plays-{s}.jsonl'] for s in SEEDS},
         design='B merges a width-50 beam for each length 2..min(9,remaining size) after every committed play. Keep first logit for duplicate spellings. Cache identical residual inventories per model seed across bonus settings. A filters the original pool.',
         timing='CUDA-synchronized wall time for additional generator plus CNN inference. Shared cache time counted once; excludes cache I/O, scoring the rollout and initial archived inference.',
         bootstrap=dict(seed=2026120103,resamples=10000,unit='whole starting rack, paired across models and conditions, within reported population'),
         examples='first rack in original order then seed at +0 for B gain, B loss, and one-tile stall'))
    configure()
    timing={}
    for s in SEEDS:
        timing[s]=run_seed(s,racks,cal[str(s)])
        save(OUT/f'complete-{s}.json',timing[s])
    save(OUT/'frozen-trajectories.json',timing)


if __name__=='__main__':main()
