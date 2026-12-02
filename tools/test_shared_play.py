"""Compare optimized search and ceilings with independent brute force."""
import itertools
from collections import Counter
import random
from string import ascii_uppercase
import unittest
from shared_play import Candidate, footprint, greedy, packed, search
from pair_oracle import actual, beam_ceiling, LexiconOracle


def counts(s):
    return [s.count(c) for c in ascii_uppercase]


def pool(mapping):
    return [Candidate(w,p,footprint(w)) for w,p in mapping.items()]


class SharedPlayTests(unittest.TestCase):
    def test_inventory_and_whole_play(self):
        lex={'TO','OT','DOG'}
        for rack,words,expected in [('TOTO',['TO','TO'],4),('TOT',['TO','TO'],0),
                                    ('TOX',['OT','TO'],0),('TODX',['TO','DX'],0)]:
            self.assertEqual(actual(words,counts(rack),lex)[1],expected)
        self.assertEqual(search(pool({'TO':.4}),packed(counts('TOTO'))),(1.6,('TO','TO')))
        self.assertEqual(greedy(pool({'TO':.4}),packed(counts('TOT'))),(.8,('TO',)))

    def test_single_on_tie(self):
        for choose in (search,greedy):
            self.assertEqual(choose(pool({'AB':1.,'CD':.5}),packed(counts('ABCD'))),(2.,('AB',)))
            self.assertEqual(choose([],0),(0.,()))

    def test_random_against_exhaustive(self):
        rng=random.Random(314)
        vocab={'AB','AA','AC','BC','BB','ABC','CAA','CC','BCAB','ABCA','CACAB'}
        oracle=LexiconOracle(vocab)
        for _ in range(150):
            text=''.join(rng.choices('ABC',k=rng.randint(3,10)))
            rack=counts(text)
            probs={w:rng.choice((.25,.5,.75,1.)) for w in sorted(vocab) if Counter(w)<=Counter(text)}
            plays=[()]+[(w,) for w in probs]+list(itertools.combinations_with_replacement(probs,2))
            legal=[ws for ws in plays if Counter(''.join(ws))<=Counter(text)]
            def expected(ws):
                p=1.
                for w in set(ws):
                    p*=probs[w]
                return len(''.join(ws))*p
            best=min(legal,key=lambda ws:(-expected(ws),len(ws),ws))
            self.assertEqual(search(pool(probs),packed(rack)),(expected(best),best))
            ceiling=max(len(''.join(ws)) for ws in legal)
            self.assertEqual(oracle.ceiling(rack),ceiling)
            self.assertEqual(beam_ceiling(probs,packed(rack),len(text)),ceiling)
