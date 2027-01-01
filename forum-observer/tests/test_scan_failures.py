import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from forum_observer.author_history import incremental_scan
from forum_observer.page_collector import _listing
from forum_observer.cycle import sync


class ScanFailureTests(unittest.TestCase):
    def test_listing_is_one_dom_snapshot_without_per_card_waits(self):
        page = Mock()
        page.locator.return_value.evaluate_all.return_value = [
            dict(author='甲', issue='283', published_at='刚刚', title='三肖',
                 body='鼠牛虎', category='澳门', href='', is_featured=True),
            dict(author='乙', issue='283', published_at='刚刚', title='三肖',
                 body='鼠牛虎', category='香港', href='', is_featured=True)]
        posts = _listing(page, '澳门')
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]['issue'], f'{datetime.now().year}283')
        self.assertTrue(posts[0]['is_featured'])
        dom_script = page.locator.return_value.evaluate_all.call_args.args[0]
        self.assertIn(".title .van19 > span.up > img.icon", dom_script)
        self.assertNotIn("textContent || '').trim() === '精'", dom_script)
        page.locator.assert_called_once_with('.forum-list > li')
        page.locator.return_value.evaluate_all.assert_called_once()
        page.locator.return_value.all.assert_not_called()

    def test_extra_featured_selector_is_used_only_when_registered(self):
        from unittest import mock
        from forum_observer import page_collector
        from forum_observer.forum49 import FEATURED_ICON_SELECTOR
        page = Mock()
        page.locator.return_value.evaluate_all.return_value = []
        # Patch the list in both cases: other tests may run forum49.run, which
        # registers its selector for the rest of that process.
        with mock.patch.object(page_collector, 'FEATURED_ICON_SELECTORS',
                               ['.title .van19 > span.up > img.icon']):
            _listing(page, None)
        default_script = page.locator.return_value.evaluate_all.call_args.args[0]
        self.assertNotIn(FEATURED_ICON_SELECTOR, default_script)
        with mock.patch.object(page_collector, 'FEATURED_ICON_SELECTORS',
                               ['.title .van19 > span.up > img.icon', FEATURED_ICON_SELECTOR]):
            _listing(page, None)
        script = page.locator.return_value.evaluate_all.call_args.args[0]
        self.assertIn('.title .van19 > span.up > img.icon, ' + FEATURED_ICON_SELECTOR, script)
        self.assertNotIn('__FEATURED_SELECTOR__', script)

    def test_expired_scan_returns_incomplete_without_browser_work(self):
        page = Mock()
        rows, audit = incremental_scan(page, Mock(), deadline=0)
        self.assertEqual(rows, [])
        self.assertTrue(audit['truncated'])
        self.assertFalse(audit['end_confirmed'])
        self.assertEqual(audit['stop_reason'], 'scan_time_budget_exhausted')
        page.evaluate.assert_not_called()

    def test_missing_issue_preserves_previous_archive(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); out = root/'out'; archive = root/'archive'
            out.mkdir(); archive.mkdir()
            previous = {'issue':'2026282','status':'incomplete_observation'}
            (archive/'latest.json').write_text(json.dumps(previous))
            (out/'status.json').write_text(json.dumps({
                'issue':None,'status':'incomplete_observation','stage':'forum_navigation',
                'raw_count':0,'fetched_at':'2026-10-10T04:00:00+00:00'}))
            history = root/'history.json'
            history.write_text(json.dumps({'records':[]}))
            sync(out, archive, history)
            self.assertEqual(json.loads((archive/'latest.json').read_text()), previous)
            self.assertIsNone(json.loads((archive/'collection-failure.json').read_text())['issue'])
            self.assertFalse((archive/'issues'/'None').exists())
