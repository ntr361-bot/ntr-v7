import tempfile
import unittest
from pathlib import Path
from engine import bootstrap, decision, replay
from run import ROOT, evaluation, freeze, persist, settle


class ActualHistoryTest(unittest.TestCase):
    def test_real_issue_prefix_and_settlement(self):
        groups = bootstrap()
        issue = 2026333
        h,p,_ = replay(groups,issue)
        active = {r[1]:r[2] for r in groups[issue]}
        report,_ = decision(issue,active,h,p)
        _,_,trials = replay(groups,issue+1)
        self.assertEqual(report['top6'],trials[-1][2])
        self.assertEqual(len(set(report['top6'])),6)
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            snapshot = store/str(issue)/'frozen.json'
            persist(snapshot,report)
            self.assertEqual(persist(snapshot,{}),report)
            s = settle(ROOT,store,issue)
            self.assertEqual(s['actual'],groups[issue][0][3])
            self.assertEqual(s,settle(ROOT,store,issue))
            self.assertEqual(s['hit']+s['reverse_hit'],1)
            self.assertEqual(set(evaluation(store)['matched']),set(active))
            self.assertEqual(len(active),11)
            self.assertEqual(freeze(ROOT,store,issue),report)
            with self.assertRaises(ValueError):
                freeze(ROOT,store,2026332)
