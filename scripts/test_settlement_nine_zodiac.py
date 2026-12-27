import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "forum-observer"))

import settlement_nine_zodiac as service

ISSUE = "2026300"
AUTO = ["鼠", "牛", "虎", "兔", "龙", "蛇"]
COMP = ["马", "羊", "猴", "鸡", "狗", "猪"]
DRAW = {"issue": ISSUE, "special_zodiac": "牛", "special_number": "30"}


def fixture(root, draw=DRAW):
    data = Path(root) / "site" / "data"
    (data / "daily-records").mkdir(parents=True)
    (data / "runtime-state.json").write_text(json.dumps({
        "predictions": [{
            "issue": ISSUE, "modelVersion": "v7_auto", "top6Zodiac": ",".join(AUTO),
            "predictTime": "2026-10-26 18:00:00",
        }],
    }, ensure_ascii=False), encoding="utf-8")
    (data / "daily-records" / "history.json").write_text(json.dumps({
        "predictions": [{
            "issue": ISSUE, "generated_at": "2026-10-26T18:00:03+00:00",
            "comprehensive_score": [{"zodiac": zodiac} for zodiac in COMP],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    return {ISSUE: draw}


class NineZodiacSettlementTests(unittest.TestCase):
    def test_zodiac_year_order(self):
        self.assertEqual(service.zodiac_year_order(ISSUE)[:4], ("马", "蛇", "龙", "兔"))
        # 2026-02-09 is before the 2026 Lunar New Year, so it is still the snake year.
        self.assertEqual(service.zodiac_year_order("2026040")[0], "蛇")

    def test_pick_nine(self):
        picks = service.pick_nine(AUTO, COMP, ISSUE)
        self.assertEqual(picks, tuple("鼠牛虎兔龙蛇马狗猪"))
        self.assertEqual(service.pick_nine(AUTO, ["鼠"], ISSUE), None)
        # comprehensive equals V7-auto: its complement is the opposite six, so all tie.
        self.assertEqual(service.pick_nine(AUTO, AUTO, ISSUE), tuple("鼠牛虎兔龙蛇马狗猪"))

    def test_apply_is_idempotent_and_publishes_series(self):
        with TemporaryDirectory() as tmp:
            draws = fixture(tmp)
            first = service.reconcile(tmp, ISSUE, draws, set(), apply=True)
            self.assertEqual(first[ISSUE]["state"], "settled")
            self.assertEqual(first[ISSUE]["picks"], list("鼠牛虎兔龙蛇马狗猪"))
            self.assertTrue(first[ISSUE]["top9_hit"])
            record_path = Path(tmp) / service.RECORD_DIR / (ISSUE + ".json")
            record = json.loads(record_path.read_text(encoding="utf-8"))
            self.assertEqual(record["actual"], "牛")
            self.assertEqual(record["special_number"], "30")
            self.assertEqual(record["sources"]["v7_auto"]["top6"], AUTO)
            self.assertEqual(record["sources"]["comprehensive"]["top6"], COMP)
            before = record_path.read_bytes()
            series = json.loads((Path(tmp) / service.SERIES).read_text(encoding="utf-8"))
            self.assertEqual(series["records"], [record])
            second = service.reconcile(tmp, ISSUE, draws, set(), apply=True)
            self.assertEqual(second[ISSUE]["state"], "settled")
            self.assertEqual(before, record_path.read_bytes())

    def test_draw_conflict_does_not_overwrite(self):
        with TemporaryDirectory() as tmp:
            fixture(tmp)
            service.reconcile(tmp, ISSUE, {ISSUE: DRAW}, set(), apply=True)
            record_path = Path(tmp) / service.RECORD_DIR / (ISSUE + ".json")
            before = record_path.read_bytes()
            conflict = dict(DRAW, special_zodiac="羊")
            result = service.reconcile(tmp, ISSUE, {ISSUE: conflict}, set(), apply=True)
            self.assertEqual(result[ISSUE]["state"], "failed")
            self.assertEqual(result[ISSUE]["reason"], "nine_settlement_conflict")
            self.assertEqual(before, record_path.read_bytes())

    def test_waiting_without_draw(self):
        with TemporaryDirectory() as tmp:
            fixture(tmp)
            result = service.reconcile(tmp, ISSUE, {}, set(), apply=True)
            self.assertEqual(result[ISSUE]["state"], "waiting")
            self.assertEqual(result[ISSUE]["reason"], "draw_unconfirmed")
            self.assertFalse((Path(tmp) / service.RECORD_DIR / (ISSUE + ".json")).exists())

    def test_verification_compares_raw_and_production_ledger(self):
        with TemporaryDirectory() as tmp:
            draws = fixture(tmp)
            service.reconcile(tmp, ISSUE, draws, set(), apply=True)
            record = json.loads((Path(tmp) / service.RECORD_DIR / (ISSUE + ".json")).read_text(encoding="utf-8"))
            series = json.loads((Path(tmp) / service.SERIES).read_text(encoding="utf-8"))

            def reader(url):
                if url.endswith(service.RECORD_DIR.as_posix() + "/" + ISSUE + ".json"):
                    return record
                if url.endswith(service.SERIES.as_posix()):
                    return series
                if "/api/nine-zodiac?issue=" in url:
                    return {"available": True, "record": record}
                raise AssertionError(url)

            verified, errors = service.verify(tmp, ISSUE, {service.MODEL_ID}, reader)
            self.assertEqual(verified, [service.MODEL_ID])
            self.assertEqual(errors, {})


if __name__ == "__main__":
    unittest.main()
