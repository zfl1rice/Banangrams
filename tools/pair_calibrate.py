"""Development-only calibration. Run from the root containing the local build archives."""
import hashlib
import json
from pathlib import Path

import numpy as np

from frozen_anagram import MANIFEST, configure, generate, load_pair

OUT = Path('build/shared-tile-pair-search-v1')
CONFIG = MANIFEST.parent
DEV = Path('build/stage2a-single/data/racks.jsonl')
FRESH = Path('build/stage2a-fresh-5000/benchmark/racks.jsonl')
BEAMS = Path('build/stage2a-all-words/benchmark')
LEX = CONFIG.parents[1] / 'data/lexicon/words.txt'
SEEDS = (11, 22, 33)
LENGTHS = range(2, 10)
RIDGE = 1e-4


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False), encoding='utf-8')


def lines(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def fit(data):
    length, x, y = np.array(data).T
    center, scale = x.mean(), x.std()
    design = np.column_stack(((x-center)/scale, length[:,None] == np.arange(2,10)))
    coef = np.zeros(9)
    for iteration in range(100):
        logits = design @ coef
        p = 1 / (1 + np.exp(-logits))
        gradient = design.T @ (p-y) / len(y) + RIDGE*coef
        if abs(gradient).max() < 1e-10:
            break
        hessian = (design.T * (p*(1-p))) @ design / len(y) + RIDGE*np.eye(9)
        coef -= np.linalg.solve(hessian, gradient)
    else:
        raise RuntimeError('calibration did not converge')
    return dict(slope=coef[0]/scale, intercepts=(coef[1:]-coef[0]*center/scale).tolist(),
                candidates=len(y), positives=int(y.sum()), iterations=iteration, gradient_max=float(abs(gradient).max()))


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    provenance = read(CONFIG/'stage2a-fresh-5000-provenance.json')
    assert digest(DEV) == provenance['sources'][str(DEV)]['sha256']
    assert digest(LEX) == read(CONFIG/'stage2a-fresh-5000-inputs.json')[r'data\lexicon\words.txt']
    plan = dict(main='a4f010136a6b2cb7dd6cd720752573744b443054', seeds=SEEDS, beam_width=50,
                development=500, evaluation=5000, shared_original_rack=True,
                dev_sha256=digest(DEV), lexicon_sha256=digest(LEX), checkpoints_sha256=digest(MANIFEST),
                fresh_racks_sha256=provenance['racks_sha256'],
                beam_hash_manifest_sha256=digest(CONFIG/'stage2a-all-words-cache-hashes.json'),
                objective='Mean candidate-occurrence logistic NLL plus 0.5e-4 times squared parameter norm; standardized raw logit, eight intercepts, no global intercept',
                selection='Expected tiles: p*length for single, p*(2*length) for copy, product of probabilities times total length for distinct words. Exact ties favor fewer words then lexicographic tuple.',
                bootstrap=dict(seed=2026120101, repetitions=10000, unit='whole rack, retaining three seed pairs'),
                bins=[i/10 for i in range(11)], examples='first occurrence in original rack order, then seed order, per category')
    save(OUT/'config.json', plan)
    racks = [r for r in lines(DEV) if r['split']=='validation']
    assert len(racks)==len({r['rack_id'] for r in racks})==500
    allowed=set(LEX.read_text().splitlines())
    configure()
    calibration={}
    for seed in SEEDS:
        pair=load_pair(seed)
        raw=OUT/f'dev-{seed}.jsonl'
        with raw.open('x') as out:
            for n in LENGTHS:
                active=[r for r in racks if sum(r['rack'])>=n]
                for i in range(0,len(active),32):
                    part=active[i:i+32]
                    for r, result in zip(part,generate(pair,[r['rack'] for r in part],n),strict=True):
                        print(json.dumps(dict(rack_id=r['rack_id'], length=n, beam=result['beam'])),file=out)
        calibration[seed]=dict(**fit([(r['length'],v,int(w in allowed)) for r in lines(raw) for w,_,v in r['beam']]),dev_beams_sha256=digest(raw))
        print('calibrated',seed,flush=True)
    save(OUT/'calibration.json',calibration)


if __name__=='__main__':
    main()
