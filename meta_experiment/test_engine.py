import tempfile
import unittest
from pathlib import Path
from engine import MODELS, bootstrap, decision, replay
from run import ROOT, evaluation, freeze, persist, settle


class ActualHistoryTest(unittest.TestCase):
    def test_real_issue_prefix_and_settlement(self):
        groups = bootstrap()
        issue = 2026333
        h,p,_ = replay(groups,issue)
        active = {r[1]:r[2] for r in groups[issue] if r[1] in MODELS}
        report,_ = decision(issue,active,h,p)
        _,_,trials = replay(groups,issue+1)
        self.assertEqual(report['top6'],trials[-1][2])
        self.assertEqual(len(set(report['top6'])),6)
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            snapshot = store/str(issue)/'frozen.json'
            persist(snapshot,report)
            self.assertEqual(persist(snapshot,{}),report)
            with self.assertRaises(ValueError):
                settle(ROOT,store,issue)
            self.assertEqual(evaluation(store)['matched'],{})
            self.assertEqual(len(active),6)
            with self.assertRaises(ValueError):
                freeze(ROOT,store,issue)
            with self.assertRaises(ValueError):
                freeze(ROOT,store,2026332)
