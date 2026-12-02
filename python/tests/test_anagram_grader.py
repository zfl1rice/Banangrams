import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from anagram_grader import grade


class GraderTests(unittest.TestCase):
    def test_one_fence_is_completed_with_separate_format_flag(self):
        import json
        data={str(n):[] for n in range(2,10)}
        plain=json.dumps(data)
        fenced='```json\n'+plain+'\n```'
        self.assertEqual(grade(fenced,'ABC',set())['status'],'completed')
        self.assertTrue(grade(fenced,'ABC',set())['markdown_fence'])
        self.assertEqual(grade(fenced,'ABC',set(),True)['status'],'partial')
        self.assertEqual(grade('comment\n'+fenced,'ABC',set())['status'],'partial')
    def test_flags_and_truncation(self):
        g=grade('{"2":[" to ","TO","TOO","TT","T O"],"3":["OOT","OT','OOT',{'TO','TOO','TT','OOT'})
        self.assertEqual((g['status'],g['score'],g['submissions']),('partial',2,5))
        self.assertTrue(g['audit'][1]['duplicate'])
        self.assertTrue(g['audit'][2]['wrong_length'])
        self.assertTrue(g['audit'][3]['inventory_error'])
        self.assertTrue(g['audit'][4]['lexicon_absent'])

    def test_cap(self):
        import json
        items=['BAD'+str(i) for i in range(50)]+['TO']
        g=grade(json.dumps({'2':items}),'TO',{'TO'})
        self.assertEqual((g['score'],g['submissions'],g['audit'][-1]['excess']),(0,50,True))

    def test_explicit_buckets_in_malformed_response(self):
        g=grade("{2: ['to', 'it'], '3': ['tot', 'unfin", 'TOIT', {'TO','IT','TOT'})
        self.assertEqual((g['status'],g['score'],g['submissions']),('partial',3,3))

    def test_invalid_slots_and_missing_final_answer(self):
        self.assertEqual(grade('', 'TO', {'TO'}, True)['score'],0)
        g=grade('{"2":["T O","TT"],"3":["TO"]}', 'TO', {'TO','TT'})
        self.assertEqual((g['score'],g['submissions']),(0,3))
