import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import settlement as service
import settlement_meta as meta

class MetaSettlementTests(unittest.TestCase):
    def test_expected_tracks_and_missing_prediction(self):
        self.assertEqual(meta.expected('2026333'),())
        self.assertEqual(meta.expected('2026334'),('meta-legacy',))
        self.assertEqual(len(meta.expected('2026335')),2)
        with TemporaryDirectory() as tmp:
            r=meta.reconcile(Path(tmp),'2026335',{},set(),apply=False)
            self.assertEqual(r['2026335']['meta-model']['state'],'waiting')
            r=meta.reconcile(Path(tmp),'2026335',{'2026335':{'special_zodiac':'鼠'}},set(),apply=False)
            self.assertEqual(r['2026335']['meta-combined']['reason'],'meta_prediction_missing')
    def test_partial_readback_never_claims_complete(self):
        report={'issue':'2026334','models':[{'id':'forum49','state':'settled'},{'id':'meta-legacy','state':'waiting'}]}
        record={'settlement':{'issue':'2026334'},'digest':'x'}
        with patch.object(service,'registry',return_value={'models':[{'id':'forum49','archive':'forum49'}]}), patch.object(service,'read_live',return_value=record), patch.object(service,'load',return_value=record):
            self.assertEqual(service.verify_ledger(report)['state'],'partial')
