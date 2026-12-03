import os
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch
from dual import dual_decision, dual_replay, valid_six
from engine import MODELS, bootstrap, replay
from codex_advisor import advise
from run import ROOT, persist, settle, journal_index

class DualTest(unittest.TestCase):
    def test_real_history_and_independent_settlement(self):
        groups=bootstrap()
        issue=2026333
        history,performance,_=replay(groups,issue)
        active={r[1]:r[2] for r in groups[issue] if r[1] in MODELS}
        r,_=dual_decision(issue,active,history,performance)
        self.assertEqual(r['schema_version'],2)
        self.assertIn(r['tracks']['model']['model'],active)
        self.assertTrue(all(valid_six(t['top6']) for t in r['tracks'].values()))
        self.assertIn(r['tracks']['meta']['strategy'],('combine/1','combine/-1','mixed'))
        b=r['tracks']['meta']
        self.assertAlmostEqual(sum(s['weight'] for s in b['sources'].values()),1.0)
        self.assertAlmostEqual(sum(b['zodiac_scores'].values()),6.0)
        for z in b['top6']:
            self.assertGreaterEqual(b['zodiac_scores'][z]+1e-10,max(b['zodiac_scores'][x] for x in b['zodiac_scores'] if x not in b['top6']))
        for m,source in b['sources'].items():
            self.assertEqual(source['original_top6'],active[m])
            self.assertAlmostEqual(b['zodiac_scores'][source['voted_top6'][0]],sum(s['weight'] for s in b['sources'].values() if source['voted_top6'][0] in s['voted_top6']))
        with tempfile.TemporaryDirectory() as tmp:
            store=Path(tmp)
            legacy=store/str(issue-1)
            persist(legacy/'frozen.json',{'issue':issue-1,'schema_version':1,'models':{},'top6':'鼠牛虎兔龙蛇'})
            persist(legacy/'settled.json',{'issue':issue-1,'actual':'鼠','hit':1})
            persist(store/str(issue)/'frozen.json',r)
            s=settle(ROOT,store,issue)
            self.assertEqual(s['statistics']['all']['n'],1)
            for name in ('model','meta'):
                self.assertEqual(s['tracks'][name]['hit'],int(s['actual'] in r['tracks'][name]['top6']))
            self.assertEqual(s,settle(ROOT,store,issue))
            self.assertEqual(len(journal_index(store)['rows']),1)
        rows=dual_replay(groups,issue+1)
        self.assertEqual(rows[-1]['tracks'],r['tracks'])
    def test_codex_validated_and_fallback(self):
        active={'v7':'鼠牛虎兔龙蛇','v7-auto':'马羊猴鸡狗猪'}
        h,p=defaultdict(dict),defaultdict(list)
        def mock(issue,report,singles,combined):
            return dict(state='used',model_strategy='v7/-1',meta_strategy='combine/1',reason='test')
        report,_=dual_decision(1,active,h,p,mock)
        self.assertEqual(report['tracks']['model']['strategy'],'v7/-1')
        self.assertEqual(report['codex']['state'],'used')
        r,_=dual_decision(1,active,h,p,lambda *a:{'state':'used','model_strategy':'mixed','meta_strategy':'v7/1'})
        self.assertEqual(r['codex']['state'],'invalid')
        with patch.dict(os.environ,{'META_CODEX_ENABLED':'false'}):
            self.assertEqual(advise(1,{}, {},{})['state'],'disabled')
