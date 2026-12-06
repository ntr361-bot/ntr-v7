import unittest
from datetime import timedelta

from ai_daily import bounds, check_snapshot, require_window


class IndependentCutoffTest(unittest.TestCase):
    def test_timing_and_no_legacy_cutoff_relabel(self):
        old, _, _ = bounds(2026340)
        cutoff, deadline, draw = bounds(2026341)
        self.assertEqual((old.minute, cutoff.minute, deadline.hour, deadline.minute, draw.minute), (40, 30, 21, 20, 30))
        with self.assertRaises(ValueError):
            require_window(2026341, cutoff - timedelta(seconds=1))
        with self.assertRaises(ValueError):
            require_window(2026341, deadline)
        observed = cutoff + timedelta(minutes=1)
        snapshot = {
            "schema_version": 2, "issue": 2026341, "input_cutoff": cutoff.isoformat(),
            "source_commit": "a" * 40, "generated_at": cutoff.isoformat(),
            "frozen_at": observed.isoformat(), "models": {
                "comprehensive": {"top6": "鼠牛虎兔龙蛇"}, "forum49": {"top6": None},
            },
        }
        self.assertEqual(check_snapshot(snapshot, 2026341, cutoff, observed),
                         {"comprehensive": "鼠牛虎兔龙蛇"})
        snapshot["input_cutoff"] = cutoff.replace(minute=40).isoformat()
        with self.assertRaisesRegex(ValueError, "snapshot cutoff mismatch"):
            check_snapshot(snapshot, 2026341, cutoff, observed)
