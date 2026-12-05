import copy
import unittest
from collections import defaultdict

from dual import dual_decision
from run import formal_pair_review

ACTIVE = {'comprehensive': '龙虎猴狗鼠蛇', 'v7-auto': '兔马蛇猪鼠虎'}
PERFORMANCE = {'comprehensive/1':[0]*30, 'comprehensive/-1':[1]*30,
               'v7-auto/1':[1]*20+[0]*10, 'v7-auto/-1':[0]*20+[1]*10}


def review(history, issue=2026350):
    h = defaultdict(dict, history)
    p = defaultdict(list, PERFORMANCE)
    report, forecasts = dual_decision(issue, ACTIVE, h, p)
    before = copy.deepcopy(report['tracks']['meta'])
    formal_pair_review(issue, report, forecasts, h)
    assert report['tracks']['meta'] == before
    return report['tracks']['model']


class FormalPairReviewTest(unittest.TestCase):
    def test_sparse_trigger_is_no_clear_edge(self):
        track = review({'comprehensive': {2026346:1, 2026347:0, 2026348:0, 2026349:0}})
        detail = track['decision_review']
        self.assertEqual(detail['signal'], 'prior_three_hits')
        self.assertEqual(detail['status'], 'no_clear_edge')
        self.assertEqual(track['strategy'], 'comprehensive/-1')

    def test_missing_history_breaks_streak(self):
        result = review({'comprehensive':{2026346:0, 2026348:0, 2026349:0}})
        self.assertEqual(result['decision_review']['signal'], 'matched_recent')

    def test_strong_candidate_can_override_baseline(self):
        periods = range(2026320, 2026350)
        h = {'comprehensive':{i:1 for i in periods},
             'v7-auto':{i: int(i!=2026349) for i in periods}}
        result = review(h)
        self.assertEqual(result['strategy'], 'v7-auto/1')
        self.assertEqual(set(result['top6']), set(ACTIVE['v7-auto']))
        self.assertEqual(result['decision_review']['status'], 'switch_supported')
        self.assertEqual(result['decision_review']['comparison']['extra_hits'], 29)
        self.assertEqual(result['decision_review']['comparison']['lost_hits'], 0)

    def test_no_target_or_future_outcomes(self):
        base = {'comprehensive':{2026347:0, 2026348:0, 2026349:0},
                'v7-auto':{2026347:1, 2026348:1, 2026349:0}}
        later = copy.deepcopy(base)
        for m in later:
            later[m].update({2026350:1, 2026351:0})
        self.assertEqual(review(base)['decision_review'], review(later)['decision_review'])


if __name__ == '__main__':
    unittest.main()
