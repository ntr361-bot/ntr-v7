"""Archive adapter for isolated META research. No network, writes only to lab storage."""
import argparse
import base64
import gzip
import json
import re
import uuid
from datetime import datetime
from pathlib import Path

from ai_daily import BJ, bounds, read, immutable, packet_from_state, settle, report
from ai_lab import canonical, digest

FILES = ("prepared", "dispatch-reserved", "dispatch-task", "accepted")
BUNDLE_SCHEMA = "meta-ai-archive-v1"
PAGE_ID = re.compile(r"[A-Za-z0-9_:-]{10,160}")


def iso(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("timezone required")
    return stamp


def pack(store, issue, phase):
    count = {"prepared": 1, "bound": 3, "accepted": 4}[phase]
    state = {name: read(store / str(issue) / (name + ".json")) for name in FILES[:count]}
    if any(item.get("issue") != issue for item in state.values()):
        raise ValueError("archive issue mismatch")
    packet_from_state(state["prepared"])
    index = {"version": BUNDLE_SCHEMA, "phase": phase, "issue": issue, "records": state}
    archive = base64.b64encode(gzip.compress(canonical(index).encode(), mtime=0)).decode()
    return {"bundle": archive, "bundle_sha256": digest(index),
            "accept_sha256": digest(state["accepted"]) if phase == "accepted" else None}


def restore(store, issue, payload):
    if set(payload) != {"bundle", "bundle_sha256", "accept_sha256"}:
        raise ValueError("invalid archive manifest fields")
    raw = base64.b64decode(payload["bundle"], validate=True)
    if len(raw) > 200_000:
        raise ValueError("archive too large")
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
        decoded = f.read(1_000_001)
    if len(decoded) > 1_000_000:
        raise ValueError("expanded archive too large")
    index = json.loads(decoded)
    if set(index) != {"version", "phase", "issue", "records"} or (
            index["version"], index["issue"], digest(index)) != (
                BUNDLE_SCHEMA, issue, payload["bundle_sha256"]):
        raise ValueError("archive version, issue or digest mismatch")
    expected = {"prepared": FILES[:1], "bound": FILES[:3], "accepted": FILES}
    state = index["records"]
    if set(state) != set(expected[index["phase"]]) or any(
            item.get("issue") != issue for item in state.values()):
        raise ValueError("archive records mismatch")
    packet_from_state(state["prepared"])
    if payload["accept_sha256"] != (digest(state["accepted"]) if "accepted" in state else None):
        raise ValueError("archive acceptance digest mismatch")
    for name, item in state.items():
        immutable(store / str(issue) / (name + ".json"), item)
    return {"phase": index["phase"], "issue": issue}


def attest(store, issue, proof, now):
    """Validate normalized evidence read from the authenticated Pages API.

    Caller must tie an authenticated read of the exact page block, its hash and
    sequence to the service change record. A caller-written timestamp is not proof.
    """
    cutoff, deadline, _ = bounds(issue)
    folder = store / str(issue)
    accepted = read(folder / "accepted.json")
    cutoff = max(cutoff, iso(read(folder / "prepared.json")["cutoff"]))
    bundle = pack(store, issue, "accepted")
    keys = {"page_id", "block_id", "block_hash", "sequence", "update_id",
            "committed_at", "bundle_sha256", "accept_sha256"}
    if set(proof) != keys or not PAGE_ID.fullmatch(proof["page_id"]):
        raise ValueError("invalid page proof")
    for key in ("block_id", "update_id"):
        if str(uuid.UUID(proof[key])) != proof[key]:
            raise ValueError("invalid page event identity")
    if not re.fullmatch(r"[0-9a-f]{64}", proof["block_hash"]) or type(proof["sequence"]) is not int or proof["sequence"] <= 0:
        raise ValueError("invalid block hash or revision")
    if any(proof[key] != bundle[key] for key in ("bundle_sha256", "accept_sha256")):
        raise ValueError("proof does not bind the accepted bundle")
    service_time = iso(proof["committed_at"])
    if not cutoff <= iso(accepted["accepted_at"]) <= service_time < deadline or service_time > now:
        raise ValueError("acceptance timestamp outside the verified window")
    return immutable(folder / "server-proof.json", {**proof, "issue": issue})


def settle_verified(store, issue, receipt, proof, now):
    checked = attest(store, issue, proof, now)
    if iso(receipt["checked_at"]) > now or iso(receipt["checked_at"]) < bounds(issue)[2]:
        raise ValueError("official receipt time invalid")
    row = settle(store, issue, receipt, now)
    verified = {"issue": issue, "record": row, "server_proof_sha256": digest(checked)}
    return immutable(store / str(issue) / "verified-score.json", verified)


def summarize_verified(store, now=None):
    # Only expose rows having all exact proof and score bindings. Other local
    # drafts, historical experiments and unverified scores do not enter totals.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        target = Path(d)
        for p in store.glob("*/verified-score.json"):
            saved = read(p)
            issue = int(p.parent.name)
            raw = read(p.with_name("settled.json"))
            proof = read(p.with_name("server-proof.json"))
            if saved != {"issue": issue, "record": raw, "server_proof_sha256": digest(proof)}:
                raise ValueError("verified score integrity failure")
            valid = attest(store, issue, {k:v for k,v in proof.items() if k != "issue"}, now or datetime.now(BJ))
            if valid["accept_sha256"] != raw["accepted_sha256"]:
                raise ValueError("score does not match accepted evidence")
            for name in ("prepared.json", "accepted.json", "settled.json"):
                immutable(target / str(issue) / name, read(p.with_name(name)))
        result = report(target, now)
        result["warning"] = "仅计入有服务端验收时间戳并独立结算的前瞻实验，不代表可预测优势。"
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("pack", "restore", "attest", "settle", "report"))
    p.add_argument("--store", required=True, type=Path)
    p.add_argument("--issue", type=int)
    p.add_argument("--phase", choices=("prepared", "bound", "accepted"))
    p.add_argument("--bundle", type=Path)
    p.add_argument("--proof", type=Path)
    p.add_argument("--receipt", type=Path)
    a = p.parse_args()
    a.store = a.store.resolve()
    repo = Path(__file__).resolve().parents[1]
    if a.store == repo or repo in a.store.parents or a.store in repo.parents:
        p.error("store must be separate from code checkout")
    now = datetime.now(BJ)
    if a.action == "report":
        result = summarize_verified(a.store, now)
    else:
        if not a.issue:
            p.error("--issue required")
        if a.action == "pack" and a.phase:
            result = pack(a.store, a.issue, a.phase)
        elif a.action == "restore" and a.bundle:
            result = restore(a.store, a.issue, read(a.bundle))
        elif a.action == "attest" and a.proof:
            result = attest(a.store, a.issue, read(a.proof), now)
        elif a.action == "settle" and a.proof and a.receipt:
            result = settle_verified(a.store, a.issue, read(a.receipt), read(a.proof), now)
        else:
            p.error("missing phase or input file for selected action")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
