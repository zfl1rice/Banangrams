"""Replay frozen fresh-rack beams, saving selections before opening any lexical labels."""
import json
import time
from contextlib import ExitStack

from pair_calibrate import OUT, CONFIG, FRESH, DEV, BEAMS, SEEDS, LENGTHS, digest, read, lines, save
from shared_play import packed, candidates, search, greedy


def main():
    plan=read(OUT/'config.json')
    calibration=read(OUT/'calibration.json')
    assert digest(FRESH)==plan['fresh_racks_sha256']
    racks=list(lines(FRESH))
    ids={r['rack_id'] for r in racks}
    assert len(ids)==len(racks)==5000 and ids.isdisjoint(r['rack_id'] for r in lines(DEV))
    manifest=CONFIG/'stage2a-all-words-cache-hashes.json'
    assert digest(manifest)==plan['beam_hash_manifest_sha256']
    hashes=read(manifest)
    timing={}
    for seed in SEEDS:
        seconds=[0.,0.]
        with ExitStack() as stack:
            streams={}
            for n in LENGTHS:
                path=BEAMS/f'candidates-{seed}-50-{n}.jsonl'
                assert digest(path)==hashes[path.name]
                streams[n]=stack.enter_context(path.open())
            output=stack.enter_context((OUT/f'selections-{seed}.jsonl').open('x'))
            for r in racks:
                capacity=packed(r['rack'])
                rows=[]
                for n in LENGTHS:
                    if n<=r['size']:
                        row=json.loads(next(streams[n]))
                        assert row['id']==f"{r['rack_id']}:{n}" and 0<len(row['beam'])<=50
                        assert all(len(w)==n for w,_,_ in row['beam'])
                        rows.extend(row['beam'])
                pool=candidates(rows,calibration[str(seed)],capacity)
                t=time.perf_counter()
                g=greedy(pool,capacity)
                u=time.perf_counter()
                p=search(pool,capacity)
                seconds[0]+=u-t
                seconds[1]+=time.perf_counter()-u
                assert p[0]>=g[0]
                print(json.dumps(dict(id=r['rack_id'],greedy=g,search=p)),file=output)
            assert all(not f.readline() for f in streams.values())
        timing[seed]=dict(greedy_seconds=seconds[0],pair_search_seconds=seconds[1],selection_sha256=digest(OUT/f'selections-{seed}.jsonl'))
        print('selected',seed,flush=True)
    save(OUT/'selection-complete.json',timing)


if __name__=='__main__':
    main()
