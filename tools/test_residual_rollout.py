"""Inventory and whole-trajectory grading regressions for multi-round play."""
import unittest
from collections import Counter
from residual_report import grade
from residual_rollout import State
from shared_play import candidates,packed


def inventory(letters):
    return tuple(letters.count(chr(65+i)) for i in range(26))


class Rollouts(unittest.TestCase):
    def test_commit_two_copies_then_filter(self):
        rack=inventory('AABBCD')
        pool=candidates([('AB',0,1),('CD',0,1)],dict(slope=1,intercepts=[0]*8),packed(rack))
        state=State(rack,{c.word:c for c in pool},frozenset(c.word for c in pool))
        state.commit(dict(words=('AB','AB'),expected=3.,p=.75))
        self.assertEqual(state.rack,inventory('CD'))
        self.assertEqual(set(state.pool),{'CD'})

    def test_only_residual_pool_can_finish_and_no_feedback(self):
        rack=dict(rack=inventory('AABC'))
        first=dict(words=['AA'],remaining='BC',new=[])
        second=dict(words=['BC'],remaining='',new=['BC'])
        a,_=grade(rack,[first],'A0',{'AA'},{},{'AA','BC'})
        self.assertEqual((a['stalled'],a['leftover']),(1,2))
        for lex,expected in [({'AA','BC'},(1,0,1)),({'BC'},(0,1,0))]:
            b,_=grade(rack,[first,second],'B0',{'AA'},{'BC':{'BC'}},lex)
            self.assertEqual((b['clear'],b['empty_invalid'],b['new_clear']),expected)

    def test_stall_even_with_earlier_nonword(self):
        result,_=grade(dict(rack=inventory('AAX')),[dict(words=['AA'],remaining='X',new=[])],
                       'A3',{'AA'},{},set())
        self.assertEqual((result['stalled'],result['leftover'],result['empty_invalid']),(1,1,0))
