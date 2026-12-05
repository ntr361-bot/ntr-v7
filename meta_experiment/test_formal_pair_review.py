import copy
import unittest

from run import formal_b_review


def track():
    return {
        'top6':'鼠牛虎兔龙蛇',
        'tracks':{'model':{'top6':'鼠牛虎兔龙蛇'}, 'meta':{
            'top6':'鼠牛虎兔龙蛇', 'zodiac_scores':{},
            'sources':{
                'near1':{'weight':.24,'voted_top6':'鼠牛虎兔龙蛇'},
                'near2':{'weight':.24,'voted_top6':'鼠牛虎兔龙蛇'},
                'near3':{'weight':.24,'voted_top6':'鼠牛虎兔龙蛇'},
                'other1':{'weight':.14,'voted_top6':'鼠牛虎兔羊马'},
                'other2':{'weight':.14,'voted_top6':'鼠牛虎龙猴马'}}}},
        'codex':{'state':'disabled'}}


class FormalBReviewTest(unittest.TestCase):
    def test_discounted_duplicate_sources_allow_b_to_differ(self):
        report = track()
        old_a = copy.deepcopy(report['tracks']['model'])
        formal_b_review(report)
        b = report['tracks']['meta']
        self.assertEqual(report['tracks']['model'], old_a)
        self.assertEqual(b['decision_review']['source_group_count'], 3)
        self.assertEqual(b['decision_review']['status'], 'diversified')
        self.assertEqual(b['decision_review']['differs_from_a'], {'b_only':'马','a_only':'蛇'})
        self.assertEqual(report['top6'], b['top6'])

    def test_no_change_just_to_differ_from_a(self):
        report = track()
        b = report['tracks']['meta']
        b['sources'] = {'one':{'weight':1.,'voted_top6':b['top6']}}
        old = b['top6']
        self.assertEqual(formal_b_review(report)['tracks']['meta']['top6'], old)
        self.assertEqual(b['decision_review']['status'],'no_clear_edge')

    def test_external_advisor_not_modified(self):
        report = track()
        report['codex']['state'] = 'used'
        old = copy.deepcopy(report)
        self.assertEqual(formal_b_review(report), old)


if __name__ == '__main__':
    unittest.main()
