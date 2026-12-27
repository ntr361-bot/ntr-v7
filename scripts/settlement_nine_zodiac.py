"""Settle the fixed nine-zodiac observation strategy with the unified draw.

The strategy is derived only from frozen formal inputs:
  V7 self-learning top6 (+1 member) and the complement of the comprehensive
  score top6 (+1 member); highest nine win; ties follow the zodiac-year order.
It never creates or changes a formal V7 prediction.
"""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

from forum_observer import cycle

MODEL_ID = "nine-zodiac"
LABEL = "固定9肖"
RULE_VERSION = "nine-v1-zodiac-year-20261227"
FIRST_ISSUE = "2026278"
ZODIACS = tuple("鼠牛虎兔龙蛇马羊猴鸡狗猪")
ZODIAC_SET = set(ZODIACS)
AUTO_VERSIONS = frozenset(("v7_auto", "v7-auto", "v7 autolearning"))
RECORD_DIR = Path("site/data/settlement/nine-zodiac/issues")
SERIES = Path("site/data/settlement/nine-zodiac.json")
LUNAR_NEW_YEAR = (
    ("2020-01-25", "鼠"), ("2021-02-12", "牛"), ("2022-02-01", "虎"),
    ("2023-01-22", "兔"), ("2024-02-10", "龙"), ("2025-01-29", "蛇"),
    ("2026-02-17", "马"), ("2027-02-06", "羊"), ("2028-01-26", "猴"),
    ("2029-02-13", "鸡"), ("2030-02-03", "狗"), ("2031-01-23", "猪"),
    ("2032-02-11", "鼠"), ("2033-01-31", "牛"), ("2034-02-19", "虎"),
    ("2035-02-08", "兔"), ("2036-01-28", "龙"), ("2037-02-15", "蛇"),
)
STABLE_FIELDS = ("schema_version", "model", "issue", "rule_version", "picks",
                 "actual", "special_number", "hit", "sources")


def stamp():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def issue_date(issue):
    value = str(issue)
    if len(value) != 7 or not value.isdigit():
        raise ValueError("nine_invalid_issue")
    number = int(value[4:])
    if not 1 <= number <= 366:
        raise ValueError("nine_invalid_issue")
    return date(int(value[:4]), 1, 1) + timedelta(days=number - 1)


def zodiac_year_order(issue):
    day = issue_date(issue)
    animal = "鼠"
    for cutoff, name in LUNAR_NEW_YEAR:
        if date.fromisoformat(cutoff) <= day:
            animal = name
        else:
            break
    start = ZODIACS.index(animal)
    return tuple(ZODIACS[(start - offset) % 12] for offset in range(12))


def first_six(values):
    out = []
    for value in values or ():
        if value in ZODIAC_SET and value not in out:
            out.append(value)
        if len(out) == 6:
            break
    return tuple(out) if len(out) == 6 else None


def split_top6(value):
    if isinstance(value, str):
        return [item.strip() for item in value.split(",")]
    if isinstance(value, (list, tuple)):
        return [item.strip() for item in value if isinstance(item, str)]
    return []


def pick_nine(v7auto_top6, comprehensive_top6, issue):
    auto = set(v7auto_top6 or ())
    comp = set(comprehensive_top6 or ())
    if (len(auto) != 6 or len(comp) != 6
            or not auto <= ZODIAC_SET or not comp <= ZODIAC_SET):
        return None
    order = {zodiac: index for index, zodiac in enumerate(zodiac_year_order(issue))}
    scored = sorted(
        ZODIACS,
        key=lambda zodiac: (
            -((1 if zodiac in auto else 0) + (1 if zodiac not in comp else 0)),
            order[zodiac],
        ),
    )
    return tuple(sorted(scored[:9], key=ZODIACS.index))


def source_maps(root):
    root = Path(root)
    runtime = read(root / "site/data/runtime-state.json")
    daily_history = read(root / "site/data/daily-records/history.json")

    auto = {}
    for row in runtime.get("predictions", []):
        issue = str(row.get("issue", ""))
        if issue < FIRST_ISSUE:
            continue
        if str(row.get("modelVersion", "")).lower() not in AUTO_VERSIONS:
            continue
        six = first_six(split_top6(row.get("top6Zodiac")))
        if not six:
            continue
        source = {
            "model_version": row.get("modelVersion"),
            "top6": six,
            "predict_time": row.get("predictTime"),
        }
        if issue in auto and auto[issue]["top6"] != six:
            raise ValueError("nine_auto_source_ambiguous")
        auto.setdefault(issue, source)

    comp = {}
    for row in daily_history.get("predictions", []):
        issue = str(row.get("issue", ""))
        if issue < FIRST_ISSUE:
            continue
        scores = row.get("comprehensive_score")
        if not isinstance(scores, list):
            continue
        six = first_six([item.get("zodiac") if isinstance(item, dict) else None for item in scores])
        if not six:
            continue
        source = {"top6": six, "generated_at": row.get("generated_at")}
        if issue in comp and comp[issue]["top6"] != six:
            raise ValueError("nine_comprehensive_source_ambiguous")
        comp.setdefault(issue, source)
    return auto, comp


def record_for(issue, auto, comp, draw):
    picks = pick_nine(auto["top6"], comp["top6"], issue)
    if picks is None:
        raise ValueError("nine_sources_invalid")
    actual = draw.get("special_zodiac")
    if actual not in ZODIAC_SET:
        raise ValueError("nine_draw_invalid")
    return {
        "schema_version": 1,
        "model": MODEL_ID,
        "label": LABEL,
        "issue": int(issue),
        "rule_version": RULE_VERSION,
        "picks": list(picks),
        "actual": actual,
        "special_number": str(draw.get("special_number", "")),
        "hit": actual in picks,
        "settled_at": stamp(),
        "sources": {
            "v7_auto": {
                "model_version": auto["model_version"],
                "top6": list(auto["top6"]),
                "predict_time": auto["predict_time"],
            },
            "comprehensive": {
                "top6": list(comp["top6"]),
                "generated_at": comp["generated_at"],
            },
        },
    }


def same_record(saved, desired):
    return all(saved.get(field) == desired.get(field) for field in STABLE_FIELDS)


def write_series(root):
    root = Path(root)
    records = []
    directory = root / RECORD_DIR
    if directory.is_dir():
        records = [read(path) for path in sorted(directory.glob("*.json"))]
    records.sort(key=lambda row: int(row["issue"]))
    payload = {
        "schema_version": 1,
        "model": MODEL_ID,
        "label": LABEL,
        "rule_version": RULE_VERSION,
        "generated_at": stamp(),
        "records": records,
    }
    cycle.atomic(root / SERIES, payload)
    return payload


def reconcile(root, target, draws, conflicts, *, apply):
    root = Path(root)
    target = str(target)
    try:
        auto, comp = source_maps(root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {target: {"state": "failed", "reason": "nine_source_unavailable",
                         "detail": str(error)}}

    issues = {issue for issue in set(auto) | set(comp) | set(draws) | set(conflicts) | {target}
              if issue >= FIRST_ISSUE}
    results = {}
    for issue in sorted(issues):
        if issue in conflicts:
            results[issue] = {"state": "failed", "reason": "draw_source_conflict"}
            continue
        draw = draws.get(issue)
        if not draw:
            results[issue] = {"state": "waiting", "reason": "draw_unconfirmed"}
            continue
        if issue not in auto or issue not in comp:
            results[issue] = {"state": "failed", "reason": "nine_prediction_missing"}
            continue
        try:
            desired = record_for(issue, auto[issue], comp[issue], draw)
            dest = root / RECORD_DIR / (issue + ".json")
            if dest.exists():
                record = read(dest)
                if not same_record(record, desired):
                    raise ValueError("nine_settlement_conflict")
                state = "settled"
            elif apply:
                cycle.atomic(dest, desired)
                if read(dest) != desired:
                    raise ValueError("nine_settlement_readback_mismatch")
                record = desired
                state = "settled"
            else:
                record = desired
                state = "ready"
            results[issue] = {
                "state": state,
                "actual": record["actual"],
                "special_number": record["special_number"],
                "picks": record["picks"],
                "top9_hit": record["hit"],
                "rule_version": record["rule_version"],
            }
        except (OSError, ValueError, KeyError, TypeError) as error:
            results[issue] = {"state": "failed",
                              "reason": str(error).splitlines()[0] or "nine_settlement_failed"}

    if apply:
        try:
            write_series(root)
        except (OSError, ValueError, KeyError, TypeError) as error:
            for outcome in results.values():
                if outcome["state"] in ("settled", "ready"):
                    outcome.update(state="failed", reason="nine_series_publish_failed",
                                   detail=str(error))
    return results


def verify(root, issue, settled, read_live):
    if MODEL_ID not in settled:
        return [], {}
    root = Path(root)
    raw = "https://raw.githubusercontent.com/ntr361-bot/ntr-v7/main/"
    base = "https://smart-ledger-cf.5rmwf2d5ff.workers.dev"
    try:
        local = read(root / RECORD_DIR / (issue + ".json"))
        if read_live(raw + RECORD_DIR.as_posix() + "/" + issue + ".json") != local:
            raise ValueError("nine_record_readback_mismatch")
        series = read(root / SERIES)
        if read_live(raw + SERIES.as_posix()) != series:
            raise ValueError("nine_series_readback_mismatch")
        expected = next(row for row in series["records"] if str(row.get("issue")) == issue)
        if expected != local:
            raise ValueError("nine_series_record_mismatch")
        live = read_live(base + "/api/nine-zodiac?issue=" + issue)
        if live.get("available") is not True or live.get("record") != local:
            raise ValueError("nine_ledger_readback_mismatch")
        return [MODEL_ID], {}
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
        return [], {MODEL_ID: str(error) or "nine_settlement_readback_failed"}
