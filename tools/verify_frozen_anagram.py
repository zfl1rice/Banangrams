import json,itertools,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from frozen_anagram import configure,load_pair,generate
configure()
base=Path('build/stage2a-all-words/benchmark')
racks=list(map(json.loads,Path('build/stage2a-fresh-5000/benchmark/racks.jsonl').open()))
for s in [11,22,33]:
    pair=load_pair(s)
    for n in range(2,10):
        part=[r for r in racks if r['size']>=n][:32]
        preds=generate(pair,[r['rack'] for r in part],n)
        with (base/f'candidates-{s}-50-{n}.jsonl').open() as f:
            for pred,r,line in zip(preds,part,itertools.islice(f,32),strict=True):
                ref=json.loads(line)
                assert ref.pop('id')==f"{r['rack_id']}:{n}" and json.loads(json.dumps(pred))==ref
    print('verified seed',s,flush=True)

