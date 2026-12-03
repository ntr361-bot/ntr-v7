"""Settle independent META AI reports against the unified verified draw."""
import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from forum_observer import cycle
from settlement_meta import read, source_before_draw

LABELS = {"meta-ai-a": "META AI 独立盲测 A组", "meta-ai-b": "META AI 独立盲测 B组"}
ZODIACS = set("鼠牛虎兔龙蛇马羊猴鸡狗猪")
REPORT = "independent.json"
RESULT = "independent-settled.json"


def valid_six(six):
    return isinstance(six, str) and len(six) == len(set(six)) == 6 and set(six) <= ZODIACS


def verified_predictions(root, issue, path, draw):
    report = read(path)
    frozen = read(path.with_name("frozen.json"))
    when = cycle.draw_time(draw)
    if report["schema_version"] != 1 or report["issue"] != int(issue) or frozen["issue"] != int(issue) or when is None:
        raise ValueError("meta_ai_identity_mismatch")
    cutoff = datetime.fromisoformat(report["input_cutoff"])
    sent = datetime.fromisoformat(report["reported_at"])
    if (cutoff.utcoffset() != timedelta(hours=8) or sent.tzinfo is None
            or cutoff.strftime("%H:%M:%S") != "20:40:00" or cutoff.strftime("%Y%j") != issue
            or not cutoff <= sent < when or report["input_cutoff"] != frozen["input_cutoff"]
            or report["source_commit"] != frozen["source_commit"]):
        raise ValueError("meta_ai_cutoff_mismatch")
    url = urlsplit(report["report_url"])
    if url.scheme != "https" or url.netloc != "chatgpt.com" or not re.fullmatch(r"/c/[0-9a-f-]{36}", url.path):
        raise ValueError("meta_ai_report_source_invalid")
    if not set(report["tracks"]) == {"a", "b"}:
        raise ValueError("meta_ai_tracks_invalid")
    a, b = (report["tracks"][key] for key in ("a", "b"))
    original = frozen["models"][a["model"]]["top6"]
    if not all(valid_six(six) for six in (original, a["top6"], b["top6"])):
        raise ValueError("meta_ai_tracks_invalid")
    direction = a["direction"]
    expected = set(original) if direction == "positive" else ZODIACS - set(original)
    if direction not in ("positive", "reverse") or set(a["top6"]) != expected:
        raise ValueError("meta_ai_a_direction_mismatch")
    source_before_draw(root, path.with_name("frozen.json"), when)
    source_before_draw(root, path, when)
    return report


def settle_one(root, path, draw, apply):
    issue = path.parent.name
    report = verified_predictions(root, issue, path, draw)
    actual = draw["special_zodiac"]
    if not isinstance(actual, str) or actual not in ZODIACS:
        raise ValueError("meta_ai_draw_invalid")
    record = {
        "schema_version": 1,
        "issue": int(issue),
        "actual": actual,
        "report_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "tracks": {key: {"top6": track["top6"], "hit": actual in track["top6"]}
                   for key, track in report["tracks"].items()},
    }
    dest = path.with_name(RESULT)
    if dest.exists():
        if read(dest) != record:
            raise ValueError("meta_ai_settlement_conflict")
    elif not apply:
        return dict.fromkeys(LABELS, {"state": "ready"})
    else:
        cycle.atomic(dest, record)
    return {model: {"state": "settled", "actual": actual,
                    "top6_hit": record["tracks"][key]["hit"]}
            for key, model in (("a", "meta-ai-a"), ("b", "meta-ai-b"))}


def reconcile(root, draws, conflicts, *, apply):
    results = {}
    store = root / "meta_experiment/journal"
    for path in sorted(store.glob("*/" + REPORT)):
        issue = path.parent.name
        if issue in conflicts:
            results[issue] = dict.fromkeys(LABELS, {"state": "failed", "reason": "draw_source_conflict"})
        elif issue not in draws:
            results[issue] = dict.fromkeys(LABELS, {"state": "waiting", "reason": "draw_unconfirmed"})
        else:
            try:
                results[issue] = settle_one(root, path, draws[issue], apply)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as error:
                results[issue] = dict.fromkeys(LABELS, {"state": "failed", "reason": str(error) or "meta_ai_settlement_failed"})
    return results


def verify(root, issue, settled, read_live):
    keys = sorted(set(LABELS) & settled)
    if not keys:
        return [], {}
    relative = Path("meta_experiment/journal") / issue
    raw = "https://raw.githubusercontent.com/ntr361-bot/ntr-v7/main/"
    try:
        for name in (REPORT, RESULT):
            path = relative / name
            if read_live(raw + path.as_posix()) != read(root / path):
                raise ValueError("meta_ai_readback_mismatch")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [], {key: str(error) for key in keys}
    return keys, {}
