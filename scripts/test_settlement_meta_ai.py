import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forum-observer"))
import settlement_meta_ai as ai


class IndependentMetaTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.issue = "2026337"
        folder = self.root / "meta_experiment/journal" / self.issue
        folder.mkdir(parents=True)
        self.path = folder / ai.REPORT
        self.draw = {"open_time": "2026-12-03T21:35:32+08:00", "special_zodiac": "蛇"}
        frozen = {"issue": 2026337, "input_cutoff": "2026-12-03T20:40:00+08:00",
                  "source_commit": "a" * 40, "models": {"v7": {"top6": "兔虎龙猴狗猪"}}}
        self.path.with_name("frozen.json").write_text(json.dumps(frozen), encoding="utf-8")
        self.report = {"schema_version": 1, "issue": 2026337, "input_cutoff": frozen["input_cutoff"],
                       "reported_at": "2026-12-03T20:50:15+08:00", "source_commit": frozen["source_commit"],
                       "report_url": "https://chatgpt.com/c/6b102eb7-3ed8-83ee-abe5-1be17811fe60",
                       "tracks": {"a": {"model": "v7", "direction": "positive", "top6": "兔虎龙猴狗猪"},
                                  "b": {"top6": "兔猪蛇虎猴马"}}}
        self.path.write_text(json.dumps(self.report), encoding="utf-8")
        self.git("init", "-q")

    def git(self, *args, stamp="2026-12-03T21:05:00+08:00"):
        env = {**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.test", *args],
                       env=env, cwd=self.root, check=True, capture_output=True)

    def commit(self, stamp="2026-12-03T21:05:00+08:00"):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture", stamp=stamp)

    def test_verified_draw_scores_both_tracks_and_is_idempotent(self):
        self.commit()
        args = self.root, {self.issue: self.draw}, set()
        self.assertEqual(ai.reconcile(*args, apply=False)[self.issue]["meta-ai-a"]["state"], "ready")
        self.assertFalse(self.path.with_name(ai.RESULT).exists())
        first = ai.reconcile(*args, apply=True)
        self.assertFalse(first[self.issue]["meta-ai-a"]["top6_hit"])
        self.assertTrue(first[self.issue]["meta-ai-b"]["top6_hit"])
        self.assertEqual(first, ai.reconcile(*args, apply=True))
        self.assertEqual(set(ai.verify(self.root, self.issue, set(ai.LABELS),
                                       lambda url: ai.read(self.path.with_name(url.split("/")[-1])))[0]),
                         set(ai.LABELS))

    def test_post_draw_git_commit_is_rejected(self):
        self.commit("2026-12-03T21:40:00+08:00")
        rows = ai.reconcile(self.root, {self.issue: self.draw}, set(), apply=True)
        self.assertEqual(rows[self.issue]["meta-ai-a"]["state"], "failed")
        self.assertFalse(self.path.with_name(ai.RESULT).exists())

    def test_conflicting_draw_is_rejected(self):
        rows = ai.reconcile(self.root, {self.issue: self.draw}, {self.issue}, apply=True)
        self.assertEqual(rows[self.issue]["meta-ai-b"]["reason"], "draw_source_conflict")
