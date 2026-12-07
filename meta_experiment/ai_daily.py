"""Prospective META research. Trusted coordinator only, never run in analyst sandbox."""
import argparse
import gzip
import json
import os
import random
import re
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from ai_lab import CODES, SCHEMA, PROMPT, canonical, digest, metrics, validate
from engine import MODELS, Z, stats
from dual import valid_six, dual_decision

BJ = timezone(timedelta(hours=8))
VERSION = "meta-ai-prospective-v1"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def ts(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t.astimezone(BJ)


from cutoff_policy import ACTUAL_START_MODE, FIRST_ACTUAL_START_ISSUE, prospective_minute


def bounds(issue):
    date = datetime.strptime(str(issue), "%Y%j").replace(tzinfo=BJ)
    if date.strftime("%Y%j") != str(issue):
        raise ValueError("invalid issue")
    return (date.replace(hour=20, minute=prospective_minute(issue)),
            date.replace(hour=21, minute=20),
            date.replace(hour=21, minute=30))


def require_window(issue, now):
    cutoff, deadline, _ = bounds(issue)
    if not cutoff <= now < deadline:
        raise ValueError("outside prospective experiment window")
    return cutoff, deadline


def immutable(path, obj):
    """Atomic first write, idempotent for identical content, fail on conflicts."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(canonical(obj).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            if read(path) != obj:
                raise ValueError("immutable record conflict: " + path.name)
        return read(path)
    finally:
        tmp.unlink()


def model_sets(models):
    if not isinstance(models, dict) or set(models) - set(MODELS):
        raise ValueError("unknown model")
    active = {}
    for m, row in models.items():
        six = row.get("top6")
        if six is None or six == "":
            continue
        if not valid_six(six):
            raise ValueError("invalid model output")
        active[m] = six
    if not active:
        raise ValueError("no valid models")
    return active


def recorded_cutoff(record, issue):
    floor, _, draw_gate = bounds(issue)
    cutoff = ts(record["input_cutoff"])
    if issue >= FIRST_ACTUAL_START_ISSUE and record.get("input_snapshot_mode") == ACTUAL_START_MODE:
        if not floor <= cutoff < draw_gate:
            raise ValueError("invalid actual-start cutoff")
    elif cutoff != floor:
        raise ValueError("snapshot cutoff mismatch")
    return cutoff


def check_snapshot(record, issue, cutoff, observed):
    if record.get("schema_version") != 2 or int(record["issue"]) != issue:
        raise ValueError("snapshot issue/schema mismatch")
    if ts(record["input_cutoff"]) != cutoff:
        raise ValueError("snapshot cutoff mismatch")
    generated, frozen = ts(record["generated_at"]), ts(record["frozen_at"])
    if not cutoff <= generated <= frozen <= observed:
        raise ValueError("snapshot timing invalid")
    if not re.fullmatch(r"[0-9a-f]{40}", record["source_commit"]):
        raise ValueError("invalid source revision")
    return model_sets(record["models"])


def history_rows(source, issue, cutoff):
    """Only previously available settled observations; ignore later issues entirely."""
    groups = {}
    path = source / "meta_experiment/history.json.gz"
    for row in json.loads(gzip.decompress(path.read_bytes())):
        i = int(row[0])
        if i >= issue:
            continue
        if len(row) < 7:
            raise ValueError("untimestamped archive row")
        draw, pred, recorded = map(ts, row[4:7])
        own_cutoff, _, _ = bounds(i)
        if not max(pred, recorded) <= own_cutoff < draw < cutoff:
            continue
        if row[1] not in MODELS or not valid_six(row[2]) or row[3] not in Z or len(row[3]) != 1:
            raise ValueError("invalid archive row")
        group = groups.setdefault(i, {"models": {}, "actual": row[3]})
        if group["actual"] != row[3] or row[1] in group["models"]:
            raise ValueError("conflicting archive")
        group["models"][row[1]] = row[2]
    journal = source / "meta_experiment/journal"
    for p in sorted(journal.glob("*/settled.json")):
        if not p.parent.name.isdigit():
            continue
        i = int(p.parent.name)
        if i >= issue or i in groups:
            continue
        rec = read(p)
        settled = ts(rec["settled_at"])
        own_cutoff, _, draw_gate = bounds(i)
        if not draw_gate <= settled < cutoff:
            continue
        if int(rec["issue"]) != i or rec["actual"] not in Z or len(rec["actual"]) != 1:
            raise ValueError("invalid previous settlement")
        f = read(p.with_name("frozen.json"))
        active = check_snapshot(f, i, recorded_cutoff(f, i), settled)
        if ts(f["frozen_at"]) >= draw_gate:
            raise ValueError("late historical snapshot")
        groups[i] = {"models": active, "actual": rec["actual"]}
    if not groups:
        raise ValueError("no cutoff-verified prior observations")
    return groups


def deterministic_baseline(groups, issue, active):
    """Recompute baseline from the identical historical observations, no AI."""
    from engine import decision
    h, p = defaultdict(dict), defaultdict(list)
    for i, g in sorted(groups.items()):
        _, forecasts = decision(i, g["models"], h, p)
        for m, six in g["models"].items():
            h[m][i] = int(g["actual"] in six)
        for key, six in forecasts.items():
            p[key].append(int(g["actual"] in six))
    report, _ = dual_decision(issue, active, h, p)
    return {k: report["tracks"][k]["top6"] for k in ("model", "meta")}


def packet_from_state(state):
    payload = state["input"]
    if digest(payload) != state["input_sha256"]:
        raise ValueError("stored input hash mismatch")
    return {"version": VERSION, "input_sha256": state["input_sha256"],
            "instruction": PROMPT.replace("Read input.json.", "Read the input object in this request.")
            + " Return only a JSON object with input_sha256 (copy exactly) and answer (schema below).",
            "answer_schema": SCHEMA, "input": payload}


def prepare(source, store, issue, now):
    cutoff, deadline = require_window(issue, now)
    folder = store / str(issue)
    existing = folder / "prepared.json"
    target = source / "meta_experiment/journal" / str(issue)
    receipt = source / "site/data/settlement/issues" / (str(issue) + ".json")
    if (target / "settled.json").exists() or (receipt.exists() and read(receipt).get("draw_confirmed")):
        raise ValueError("target already settled or draw confirmed")
    snap = read(target / "frozen.json")
    cutoff = recorded_cutoff(snap, issue)
    if snap.get("input_snapshot_mode") == ACTUAL_START_MODE and issue >= FIRST_ACTUAL_START_ISSUE:
        pin = read(target / "inputs.json")
        if any(pin.get(k) != snap.get(k) for k in ("issue", "input_snapshot_mode", "input_cutoff", "source_commit")):
            raise ValueError("input lock differs from frozen snapshot")
        if cutoff >= deadline:
            raise ValueError("locked input is too late for independent experiment")
    active = check_snapshot(snap, issue, cutoff, now)
    snap_hash = digest(snap)
    if existing.exists():
        state = read(existing)
        if state["issue"] != issue or state["snapshot_sha256"] != snap_hash:
            raise ValueError("snapshot changed after preparation")
        return packet_from_state(state)
    if len(active) < 2:
        raise ValueError("need at least two valid models for baseline")
    groups = history_rows(source, issue, cutoff)
    baseline = deterministic_baseline(groups, issue, active)
    codes = list(CODES)
    random.SystemRandom().shuffle(codes)
    mapping = dict(zip(Z, codes))
    encode = lambda six: sorted(mapping[z] for z in six)
    payload = {"symbols": CODES,
               "past": [{"models": {m: encode(six) for m, six in sorted(g["models"].items())},
                         "actual": mapping[g["actual"]]} for _, g in sorted(groups.items())],
               "current_models": {m: encode(six) for m, six in sorted(active.items())}}
    state = {"version": VERSION, "issue": issue, "cutoff": cutoff.isoformat(),
             "deadline": deadline.isoformat(), "prepared_at": now.isoformat(),
             "snapshot_sha256": snap_hash, "source_commit": snap["source_commit"],
             "mapping": mapping, "baseline": {k: encode(v) for k, v in baseline.items()},
             "input_sha256": digest(payload), "input": payload}
    immutable(existing, state)
    return packet_from_state(state)


def reserve(store, issue, now):
    require_window(issue, now)
    folder = store / str(issue)
    state = read(folder / "prepared.json")
    packet_from_state(state)
    path = folder / "dispatch-reserved.json"
    if path.exists() or (folder / "accepted.json").exists():
        raise ValueError("already reserved; reconcile existing dispatch, never launch again")
    # Exclusive creation: only the first successful caller receives permission to submit.
    with path.open("x", encoding="utf-8") as f:
        json.dump({"issue": issue, "input_sha256": state["input_sha256"],
                   "reserved_at": now.isoformat()}, f)
        f.flush()
        os.fsync(f.fileno())
    return {"dispatch_allowed": True, "input_sha256": state["input_sha256"]}


def bind_task(store, issue, receipt, now):
    require_window(issue, now)
    folder = store / str(issue)
    reserved = read(folder / "dispatch-reserved.json")
    if set(receipt) != {"task_id", "environment", "started_at"}:
        raise ValueError("invalid dispatch receipt")
    task_id = str(UUID(receipt["task_id"]))
    if receipt["environment"] != "META-AI-LAB" or not ts(reserved["reserved_at"]) <= ts(receipt["started_at"]) <= now:
        raise ValueError("invalid dispatch environment or time")
    for p in store.glob("*/dispatch-task.json"):
        if p.parent != folder and read(p)["task_id"] == task_id:
            raise ValueError("duplicate task ID")
    return immutable(folder / "dispatch-task.json", {**receipt, "task_id": task_id,
                     "issue": issue, "input_sha256": reserved["input_sha256"]})


def accept(store, issue, response, receipt, now):
    _, deadline = require_window(issue, now)
    folder = store / str(issue)
    state = read(folder / "prepared.json")
    packet = packet_from_state(state)
    if state["issue"] != issue or set(response) != {"input_sha256", "answer"}:
        raise ValueError("response structure/issue mismatch")
    if response["input_sha256"] != packet["input_sha256"]:
        raise ValueError("wrong input hash")
    if set(receipt) != {"task_id", "environment", "status", "started_at", "completed_at"}:
        raise ValueError("invalid task receipt")
    task_id = str(UUID(receipt["task_id"]))
    dispatched = read(folder / "dispatch-task.json")
    if (dispatched["task_id"] != task_id or dispatched["input_sha256"] != packet["input_sha256"]
            or ts(dispatched["started_at"]) != ts(receipt["started_at"])):
        raise ValueError("answer does not match reserved task")
    if receipt["environment"] != "META-AI-LAB" or receipt["status"] != "completed":
        raise ValueError("wrong task environment or state")
    if not ts(state["prepared_at"]) <= ts(receipt["started_at"]) <= ts(receipt["completed_at"]) <= now < deadline:
        raise ValueError("invalid or late task timestamps")
    a, b = validate(response["answer"], packet["input"])
    path = folder / "accepted.json"
    evidence = {"version": VERSION, "issue": issue, "prepared_sha256": digest(state),
                "input_sha256": packet["input_sha256"], "task_id": task_id,
                "task_receipt": receipt, "response": response, "a": a, "b": b,
                "provenance": "coordinator-attested; not independently authenticated"}
    if path.exists():
        old = read(path)
        if {k: v for k, v in old.items() if k != "accepted_at"} != evidence:
            raise ValueError("conflicting repeat answer")
        return old
    for p in store.glob("*/accepted.json"):
        if read(p)["task_id"] == task_id:
            raise ValueError("task ID already used")
    return immutable(path, {**evidence, "accepted_at": now.isoformat()})


def settle(store, issue, receipt, now):
    _, deadline, draw_gate = bounds(issue)
    if now < draw_gate:
        raise ValueError("not yet settlement window")
    if int(receipt["issue"]) != issue or receipt.get("draw_confirmed") is not True:
        raise ValueError("draw unconfirmed")
    actuals = {r["actual"] for r in receipt["models"] if r.get("state") == "settled" and r.get("actual")}
    if len(actuals) != 1:
        raise ValueError("inconsistent official receipt")
    actual, = actuals
    if len(actual) != 1 or actual not in Z:
        raise ValueError("invalid actual")
    folder = store / str(issue)
    state, accepted = read(folder / "prepared.json"), read(folder / "accepted.json")
    if accepted["prepared_sha256"] != digest(state) or accepted["issue"] != issue:
        raise ValueError("prepared record mismatch")
    if not ts(accepted["accepted_at"]) < deadline:
        raise ValueError("late answer")
    a, b = validate(accepted["response"]["answer"], packet_from_state(state)["input"])
    if (a, b) != (accepted["a"], accepted["b"]) or accepted["response"]["input_sha256"] != state["input_sha256"]:
        raise ValueError("stored answer mismatch")
    symbol = state["mapping"][actual]
    result = {"version": VERSION, "issue": issue, "actual": actual,
              "accepted_sha256": digest(accepted), "receipt_sha256": digest(receipt),
              "a_hit": int(symbol in a), "b_hit": int(symbol in b),
              "baseline_a_hit": int(symbol in state["baseline"]["model"]),
              "baseline_b_hit": int(symbol in state["baseline"]["meta"]),
              "provenance": accepted["provenance"]}
    path = folder / "settled.json"
    if path.exists():
        old = read(path)
        # Later official receipt revisions may add fields; never change the score.
        if {k: v for k, v in old.items() if k not in ("settled_at", "receipt_sha256")} != {k: v for k, v in result.items() if k != "receipt_sha256"}:
            raise ValueError("settlement conflict")
        return old
    return immutable(path, {**result, "settled_at": now.isoformat()})


def report(store, now=None):
    now = now or datetime.now(BJ)
    rows, pending = [], []
    for p in sorted(store.glob("*/prepared.json")):
        s = read(p)
        a, r = p.with_name("accepted.json"), p.with_name("settled.json")
        if r.exists():
            v = read(r)
            if not a.exists() or v["accepted_sha256"] != digest(read(a)):
                raise ValueError("settlement integrity failure")
            rows.append(v)
        else:
            expired = now >= ts(s["deadline"])
            if a.exists():
                state = "awaiting_settlement"
            elif expired:
                state = "missed_deadline"
            elif p.with_name("dispatch-task.json").exists():
                state = "awaiting_answer"
            elif p.with_name("dispatch-reserved.json").exists():
                state = "dispatch_uncertain"
            else:
                state = "prepared"
            pending.append({"issue": s["issue"], "state": state})
    summary = {}
    for name in ("a", "b", "baseline_a", "baseline_b"):
        hits = [r[name + "_hit"] for r in rows]
        summary[name] = {"all": metrics(hits), "rolling": stats(hits)}
    for name in ("a", "b"):
        summary[name]["paired"] = {
            "ai_only_hit": sum(r[name+"_hit"] > r["baseline_"+name+"_hit"] for r in rows),
            "baseline_only_hit": sum(r[name+"_hit"] < r["baseline_"+name+"_hit"] for r in rows)}
    return {"version": VERSION, "settled_count": len(rows), "pending": pending,
            "statistics": summary, "rows": rows, "random_reference": 0.5,
            "warning": "Coordinator-attested research only. External task and timestamp provenance must be independently verified; not a demonstrated predictive edge."}


def selftest():
    import unittest
    class Tests(unittest.TestCase):
        def test_prospective_lifecycle(self):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                source, store = root / "source", root / "lab"
                issue = 2026337
                cutoff, deadline, gate = bounds(issue)
                now = cutoff + timedelta(minutes=5)
                journal = source / "meta_experiment/journal" / str(issue)
                old, _, olddraw = bounds(issue-1)
                archive = [[issue-1, "v7", Z[:6], Z[0], olddraw.isoformat(),
                            old.isoformat(), old.isoformat()]]
                hist = source / "meta_experiment/history.json.gz"
                hist.parent.mkdir(parents=True)
                hist.write_bytes(gzip.compress(json.dumps(archive).encode()))
                snap = {"schema_version": 2, "issue": issue, "input_cutoff": cutoff.isoformat(),
                        "generated_at": cutoff.isoformat(), "frozen_at": now.isoformat(),
                        "source_commit": "a"*40, "models": {"v7": {"top6": Z[:6]},
                        "ensemble": {"top6": Z[6:]}}}
                immutable(journal/"frozen.json", snap)
                with self.assertRaises(ValueError):
                    prepare(source, store, issue, cutoff-timedelta(seconds=1))
                request = prepare(source, store, issue, now)
                self.assertEqual(request, prepare(source, store, issue, now))
                self.assertEqual(set(request["input"]), {"symbols", "past", "current_models"})
                self.assertNotIn(str(issue), canonical(request))
                self.assertNotIn("mapping", request)
                answer = {"input_sha256": request["input_sha256"], "answer":
                          {"a_model": "v7", "a_direction": "positive", "b_six": CODES[:6], "reason": "synthetic"}}
                r = {"task_id": "00000000-0000-4000-8000-000000000001", "environment": "META-AI-LAB",
                     "status": "completed", "started_at": now.isoformat(),
                     "completed_at": (now+timedelta(minutes=1)).isoformat()}
                later = now+timedelta(minutes=2)
                reserve(store, issue, now)
                with self.assertRaises(ValueError):
                    reserve(store, issue, now)
                bind_task(store, issue, {k: r[k] for k in ("task_id", "environment", "started_at")}, later)
                with self.assertRaises(ValueError):
                    accept(store, issue, {**answer, "input_sha256": "wrong"}, r, later)
                with self.assertRaises(ValueError):
                    accept(store, issue, answer, {**r, "environment": "Default"}, later)
                with self.assertRaises(ValueError):
                    accept(store, issue, answer, r, deadline)
                accepted = accept(store, issue, answer, r, later)
                self.assertEqual(accepted, accept(store, issue, answer, r, later+timedelta(seconds=1)))
                official = {"issue": issue, "draw_confirmed": True,
                            "models": [{"state": "settled", "actual": Z[0]}]}
                with self.assertRaises(ValueError):
                    settle(store, issue, official, later)
                with self.assertRaises(ValueError):
                    settle(store, issue, {**official, "draw_confirmed": False}, gate)
                scored = settle(store, issue, official, gate)
                self.assertEqual(scored["a_hit"], 1)
                self.assertEqual(scored, settle(store, issue, official, gate+timedelta(minutes=1)))
                self.assertEqual(report(store)["settled_count"], 1)
                from ai_daily_evidence import pack, restore, attest, settle_verified, summarize_verified
                bundle = pack(store, issue, "accepted")
                restored = root / "restored"
                self.assertEqual(restore(restored, issue, bundle)["phase"], "accepted")
                self.assertEqual(read(restored / str(issue) / "accepted.json"), accepted)
                with self.assertRaises(ValueError):
                    restore(restored, issue, {**bundle, "bundle_sha256": "0"*64})
                proof = {"page_id": "page_synthetic", "block_id": r["task_id"],
                         "block_hash": "a"*64, "sequence": 1, "update_id": r["task_id"],
                         "committed_at": (later+timedelta(seconds=2)).isoformat(),
                         "bundle_sha256": bundle["bundle_sha256"], "accept_sha256": bundle["accept_sha256"]}
                with self.assertRaises(ValueError):
                    attest(restored, issue, {**proof, "committed_at": deadline.isoformat()}, gate)
                with self.assertRaises(ValueError):
                    attest(restored, issue, {**proof, "accept_sha256": "0"*64}, gate)
                self.assertEqual(summarize_verified(store, gate)["settled_count"], 0)
                official = {**official, "checked_at": gate.isoformat()}
                scored_verified = settle_verified(restored, issue, official, proof, gate)
                self.assertEqual(scored_verified["record"]["a_hit"], 1)
                self.assertEqual(summarize_verified(restored, gate)["settled_count"], 1)
                self.assertEqual(scored_verified, settle_verified(restored, issue, official, proof, gate))
                with self.assertRaises(ValueError):
                    settle(store, issue, {**official, "models": [{"state": "settled", "actual": Z[-1]}]}, gate)
    if not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful():
        raise SystemExit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "reserve", "bind-task", "accept", "settle", "report", "selftest"])
    p.add_argument("--source", type=Path)
    p.add_argument("--store", type=Path)
    p.add_argument("--issue", type=int)
    p.add_argument("--response", type=Path)
    p.add_argument("--receipt", type=Path)
    args = p.parse_args()
    if args.action == "selftest":
        return selftest()
    if not args.store:
        p.error("--store required")
    store = args.store.resolve()
    repo = Path(__file__).resolve().parents[1]
    roots = [repo] + ([args.source.resolve()] if args.source else [])
    if any(store == r or r in store.parents or store in r.parents for r in roots):
        p.error("store must be separate from source and code checkout")
    now = datetime.now(BJ)
    issue = args.issue or int(now.strftime("%Y%j"))
    if args.action == "prepare":
        if not args.source:
            p.error("--source required")
        result = prepare(args.source.resolve(), store, issue, now)
    elif args.action == "reserve":
        result = reserve(store, issue, now)
    elif args.action == "bind-task":
        if not args.receipt:
            p.error("--receipt required")
        result = bind_task(store, issue, read(args.receipt), now)
    elif args.action == "accept":
        if not args.response or not args.receipt:
            p.error("--response and --receipt required")
        result = accept(store, issue, read(args.response), read(args.receipt), now)
    elif args.action == "settle":
        if not args.receipt:
            p.error("--receipt required")
        result = settle(store, issue, read(args.receipt), now)
    else:
        result = report(store)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
