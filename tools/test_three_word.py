from collections import Counter
from itertools import combinations_with_replacement
from math import prod
import random
import unittest
from shared_play import packed
from test_shared_play import counts,pool
from triple_select import select
from triple_oracle import RackOracle
from triple_grade import grade


class Triples(unittest.TestCase):
    def test_copy_and_bonus(self):
        rack=counts('ABABCC')
        res=select(pool({'AB':.9,'CC':.8}),packed(rack),6)
        self.assertEqual(res['three3']['words'],('AB','AB','CC'))
        self.assertAlmostEqual(res['three3']['expected'],9*.9*.8)
        self.assertEqual(grade(['AB','AB','CC'],rack,{'AB'},3,3),
                         dict(tiles=0,attempt=1,clear=0,invalid=1,score=0))
        self.assertEqual(grade(['AB','AB','AB'],rack,{'AB'},3,3)['invalid'],1)
        self.assertEqual(grade(['AB','AB','CC'],rack,{'AB','CC'},3,3)['score'],9)
        res=select(pool({'AB':1.,'CD':.4}),packed(counts('ABCD')),4)
        self.assertEqual(res['two0']['words'],('AB',))
        self.assertEqual(res['two3']['words'],('AB','CD'))

    def test_exact(self):
        rng=random.Random(9175)
        for _ in range(160):
            text=''.join(rng.choices('ABC',k=rng.randint(3,11)))
            words=sorted(w for w in ['AB','AA','BA','CA','BB','AC','CC','CAB','ABBC','ACAA']
                         if Counter(w)<=Counter(text))
            p={w:rng.choice((.25,.5,.75,1.)) for w in words}
            r=counts(text)
            actual=select(pool(p),packed(r),len(text))
            oracle=RackOracle(r,words)
            for k,method in [(2,'two'),(3,'three')]:
                plays=[t for j in range(k+1) for t in combinations_with_replacement(words,j)
                       if Counter(''.join(t))<=Counter(text)]
                maximum=max(len(''.join(t)) for t in plays)
                self.assertIsNotNone(oracle.witness(maximum,k))
                for target in range(maximum+1,min(len(text),9*k)+1):
                    self.assertIsNone(oracle.witness(target,k))
                for b in (0,3):
                    def key(t):
                        size=len(''.join(t))
                        return (-prod(p[w] for w in sorted(set(t)))*(size+b*(size==len(text))),len(t),t)
                    self.assertEqual(actual[method+str(b)]['words'],min(plays,key=key))
                    if k==3:
                        fixed=actual['two'+str(b)]['words']
                        choices=[t for t in plays if t==fixed or (len(t)==len(fixed)+1 and Counter(fixed)<=Counter(t))]
                        self.assertEqual(actual['append'+str(b)]['words'],min(choices,key=key))
