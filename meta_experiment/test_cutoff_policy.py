import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cutoff_policy import prospective_minute
from run import freeze


class CutoffTest(unittest.TestCase):
    def test_previous_issues_keep_original_cutoff(self):
        self.assertEqual(prospective_minute(2026340), 40)
        self.assertEqual(prospective_minute(2026341), 30)

    def test_first_early_issue_uses_only_data_committed_by_2030(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            issue = 2026341
            data = root / "site/data"
            (data / "daily-records").mkdir(parents=True)
            (data / f"daily-records/{issue}.json").write_text(json.dumps({
                "issue": issue, "source_issue": issue - 1, "status": "success", "verification": {},
                "generated_at": "2026-12-07T20:10:00+08:00",
                "ai_zodiac": {"v65_all": {"top6": "鼠牛虎兔龙蛇"}},
            }))
            runtime = data / "runtime-state.json"
            runtime.write_text('{"predictions":[]}')
            def commit(at):
                subprocess.run(["git", "-C", tmp, "add", "."], check=True)
                subprocess.run(["git", "-C", tmp, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                                "commit", "-qm", "test"], check=True,
                               env={**os.environ, "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at})
                return subprocess.check_output(["git", "-C", tmp, "rev-parse", "HEAD"], text=True).strip()
            before = commit("2026-12-07T20:29:57+08:00")
            runtime.write_text(json.dumps({"predictions": [{
                "issue": issue, "modelVersion": "v7", "analysisPeriods": 7000,
                "predictTime": "2026-12-07T20:29:58+08:00", "top6Zodiac": "鼠,牛,虎,兔,龙,蛇",
            }]}))
            commit("2026-12-07T20:30:02+08:00")
            (root / "meta_experiment").mkdir()
            (root / "meta_experiment/active-policy.json").write_text('{"version":"test","strategy":"dual-track"}')
            forum = SimpleNamespace(FIRST_ISSUE="2026330", latest=Mock(return_value=None))
            with patch.dict(sys.modules, {"forum_observer": SimpleNamespace(collection_result=forum)}), \
                 patch("run.ROOT", root), patch("run.history", return_value=({}, {}, None)), \
                 patch("run.dual_decision", return_value=({"schema_version": 2}, None)) as decide, \
                 patch("run.datetime") as clock:
                clock.fromisoformat.side_effect = datetime.fromisoformat
                clock.now.return_value = datetime.fromisoformat("2026-12-07T20:29:59+08:00")
                with self.assertRaisesRegex(ValueError, "20:30"):
                    freeze(root, root / "journal", issue)
                clock.now.return_value = datetime.fromisoformat("2026-12-07T20:30:05+08:00")
                report = freeze(root, root / "journal", issue)
                self.assertEqual(report["source_commit"], before)
                self.assertEqual(report["input_cutoff"], "2026-12-07T20:30:00+08:00")
                self.assertEqual(report["missing_at_cutoff"], ["forum49", "forum-observer"])
                self.assertEqual(decide.call_args.args[1], {"v65-all": "鼠牛虎兔龙蛇"})
                self.assertEqual(forum.latest.call_count, 2)
                self.assertTrue(all(c.args[2].minute == 30 for c in forum.latest.call_args_list))
