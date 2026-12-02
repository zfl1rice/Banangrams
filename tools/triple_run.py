"""Verify and replay archived input streams; this stage has no dictionary input."""
import json,time
from contextlib import ExitStack
from pathlib import Path
from pair_calibrate import CONFIG, FRESH, BEAMS, OUT as PRIOR, SEEDS, LENGTHS, digest,read,save,lines
from shared_play import packed,candidates
from triple_select import select

OUT=Path('build/shared-tile-triples-v1')
DOC=CONFIG.parents[1]/'docs/shared-tile-experiment'
HASHES=read(DOC/'artifact-hashes.json')


def original(name):
    path=PRIOR/name
    assert digest(path)==HASHES[name],name
    return path


def streams_for(stack,seed):
    hashes=read(CONFIG/'stage2a-all-words-cache-hashes.json')
    streams={}
    for n in LENGTHS:
        path=BEAMS/f'candidates-{seed}-50-{n}.jsonl'
        assert digest(path)==hashes[path.name]
        streams[n]=stack.enter_context(path.open())
    return streams


def beam_rows(streams,r):
    rows=[]
    for n,f in streams.items():
        if r['size']>=n:
            row=json.loads(next(f))
            assert row['id']==f"{r['rack_id']}:{n}" and all(len(w)==n for w,_,_ in row['beam'])
            rows.extend(row['beam'])
    return rows


def main():
    OUT.mkdir(exist_ok=False,parents=True)
    config=read(original('config.json'))
    assert digest(FRESH)==config['fresh_racks_sha256']
    assert digest(CONFIG/'stage2a-all-words-cache-hashes.json')==config['beam_hash_manifest_sha256']
    weights=read(CONFIG/'checkpoints.json')
    assert digest(CONFIG/'checkpoints.json')==config['checkpoints_sha256'] and len(weights)==6
    for w in weights:
        assert digest(CONFIG.parents[1]/w['path'])==w['sha256']
    cal=read(original('calibration.json'))
    save(OUT/'config.json',dict(parent='da54183051ac0fed51ae0c20a3ae09466b807734',racks=str(FRESH),fresh_sha256=digest(FRESH),
         checkpoints=weights,calibration_path=str(original('calibration.json')),calibration_sha256=HASHES['calibration.json'],
         beams=dict(path=str(BEAMS),hashes=read(CONFIG/'stage2a-all-words-cache-hashes.json')),bonuses=[0,3],limits=[2,3],
         bootstrap=dict(seed=2026120102,resamples=10000,unit='whole rack keeping all seed/condition observations'),
         bins=[i/10 for i in range(11)],examples='first in rack order then seed; demonstrate joint advantage at +0 and changed realized tiles or clearance at +3'))
    racks=list(lines(FRESH))
    assert len(racks)==len({r['rack_id'] for r in racks})==5000
    timing={}
    for seed in SEEDS:
        elapsed=0.
        with ExitStack() as stack:
            streams=streams_for(stack,seed)
            old=lines(original(f'selections-{seed}.jsonl'))
            out=stack.enter_context((OUT/f'plays-{seed}.jsonl').open('x'))
            for i,(r,ref) in enumerate(zip(racks,old,strict=True),1):
                cap=packed(r['rack'])
                pool=candidates(beam_rows(streams,r),cal[str(seed)],cap)
                t=time.perf_counter()
                result=select(pool,cap,r['size'])
                elapsed+=time.perf_counter()-t
                assert ref['id']==r['rack_id'] and tuple(ref['search'][1])==result['two0']['words'] and ref['search'][0]==result['two0']['expected']
                print(json.dumps(dict(id=ref['id'],plays=result),separators=(',',':')),file=out)
                if i%1000==0:print(seed,i,flush=True)
            assert all(not f.readline() for f in streams.values())
        timing[seed]=dict(seconds=elapsed,sha256=digest(OUT/f'plays-{seed}.jsonl'))
    save(OUT/'selection-complete.json',timing)


if __name__=='__main__':
    main()
