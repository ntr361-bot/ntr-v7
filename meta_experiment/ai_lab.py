"""Independent META AI lab. No production writes, scheduling or API-key login."""
import argparse
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from engine import Z, MODELS, bootstrap
from dual import dual_replay, valid_six

VERSION = "meta-ai-lab-v1"
CODES = [f"Z{i:02d}" for i in range(1, 13)]
PROMPT = """You are a blinded statistical research analyst, not a betting adviser.
Read input.json. Examine only the included prior observations and current model outputs.
Use your own statistical analysis, including model stability, overlap, sample size,
rolling validation and multiple-testing risk. You may read and analyze the supplied file
with local tools, but do not access other files, repositories, credentials or the internet.
The target outcome and real date are deliberately withheld. A group: choose exactly one
available model and positive or reverse direction. B group: choose any six distinct
symbols independently, not limited to precomputed candidate strategies. Explain the
evidence and uncertainty. Do not infer the outcome from external knowledge. Return JSON
matching the schema. A fair random six-symbol set has expected coverage 50%."""
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "a_model": {"type": "string"}, "a_direction": {"type": "string", "enum": ["positive", "reverse"]},
        "b_six": {"type": "array", "items": {"type": "string", "enum": CODES}},
        "reason": {"type": "string"},
    },
    "required": ["a_model", "a_direction", "b_six", "reason"],
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_new(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def clean(groups):
    result = {}
    for issue, rows in sorted(groups.items()):
        active = {}
        actuals = set()
        for row in rows:
            if len(row) < 7 or int(row[0]) != int(issue) or row[1] not in MODELS:
                raise ValueError("invalid historical evidence")
            if not valid_six(row[2]) or row[3] not in Z or row[1] in active:
                raise ValueError("invalid or duplicate model evidence")
            active[row[1]] = row[2]
            actuals.add(row[3])
        if len(actuals) != 1:
            raise ValueError("conflicting outcome")
        result[int(issue)] = rows
    return result


def case_payload(groups, target, active, seed, cutoff):
    codes = list(CODES)
    random.Random(f"{seed}/{target}").shuffle(codes)
    mapping = dict(zip(Z, codes))
    encode = lambda six: sorted(mapping[z] for z in six)
    history = []
    for issue, rows in sorted(groups.items()):
        if issue >= target:
            continue
        # Draw and recorded prediction evidence must precede this target cutoff.
        if any(max(datetime.fromisoformat(r[4]), datetime.fromisoformat(r[5]),
                   datetime.fromisoformat(r[6])) >= cutoff for r in rows):
            continue
        history.append({"models": {r[1]: encode(r[2]) for r in rows},
                        "actual": mapping[rows[0][3]]})
    payload = {"symbols": CODES, "past": history,
               "current_models": {m: encode(six) for m, six in sorted(active.items())}}
    return payload, mapping


def validate(answer, payload):
    if set(answer) != set(SCHEMA["required"]):
        raise ValueError("unexpected output fields")
    m = answer["a_model"]
    if m not in payload["current_models"] or answer["a_direction"] not in ("positive", "reverse"):
        raise ValueError("invalid A group")
    b = answer["b_six"]
    if not isinstance(b, list) or len(b) != 6 or len(set(b)) != 6 or not set(b) <= set(CODES):
        raise ValueError("invalid B group")
    if not isinstance(answer["reason"], str) or not answer["reason"].strip() or len(answer["reason"]) > 12000:
        raise ValueError("missing or excessive reasoning")
    a = set(payload["current_models"][m])
    if answer["a_direction"] == "reverse":
        a = set(CODES) - a
    return sorted(a), sorted(b)


def prepare(out, count, seed):
    if out.exists():
        raise ValueError("use a new experiment directory")
    if not 1 <= count <= 100:
        raise ValueError("case count must be 1..100")
    groups = clean(bootstrap())
    baseline = {int(r["issue"]): r for r in dual_replay(groups)}
    eligible = sorted(baseline)[-count:]
    if not eligible:
        raise ValueError("no eligible historical cases")
    manifest = {"version": VERSION, "requested": count, "cases": []}
    for seq, issue in enumerate(eligible, 1):
        rows = groups[issue]
        draw = datetime.fromisoformat(rows[0][4])
        cutoff = draw.replace(hour=20, minute=40, second=0, microsecond=0)
        payload, mapping = case_payload(groups, issue, {r[1]: r[2] for r in rows}, seed, cutoff)
        case = f"case-{seq:03d}"
        write_new(out / "inputs" / f"{case}.json", payload)
        manifest["cases"].append({"case": case, "issue": issue, "input_sha256": digest(payload),
            "actual": mapping[rows[0][3]], "baseline_a_hit": baseline[issue]["model_hit"],
            "baseline_b_hit": baseline[issue]["meta_hit"]})
    write_new(out / "control.json", manifest)
    return {"cases": len(eligible), "requested": count, "eligible_total": len(baseline),
            "first_issue": eligible[0], "last_issue": eligible[-1],
            "baseline_a_hits": sum(c["baseline_a_hit"] for c in manifest["cases"]),
            "baseline_b_hits": sum(c["baseline_b_hit"] for c in manifest["cases"])}


def verified_input(out, case):
    payload = read(out / "inputs" / (case["case"] + ".json"))
    if digest(payload) != case["input_sha256"]:
        raise ValueError("input hash mismatch")
    return payload


def infer(out, limit):
    """Explicit local subscription CLI invocation; never set API-key login."""
    cli = shutil.which("codex")
    if not cli:
        raise RuntimeError("Codex CLI not installed in this execution environment")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be 1..100")
    done = []
    for case in read(out / "control.json")["cases"]:
        dest = out / "answers" / (case["case"] + ".json")
        if dest.exists():
            continue
        payload = verified_input(out, case)
        with tempfile.TemporaryDirectory(prefix="meta-ai-lab-") as tmp:
            root = Path(tmp)
            write_new(root / "input.json", payload)
            write_new(root / "schema.json", SCHEMA)
            # Reuse local Codex auth; do not pass API keys or GitHub/ledger tokens.
            env = {k: v for k, v in os.environ.items() if k in (
                "PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT",
                "TEMP", "TMP", "LANG", "LC_ALL", "CODEX_HOME")}
            cmd = [cli, "exec", "--skip-git-repo-check", "--sandbox", "read-only",
                   "--output-schema", str(root / "schema.json"),
                   "--output-last-message", str(root / "answer.json"), "-"]
            result = subprocess.run(cmd, input=PROMPT, text=True, encoding="utf-8",
                                    cwd=root, env=env, capture_output=True, timeout=180)
            if result.returncode or not (root / "answer.json").exists():
                raise RuntimeError("Codex execution failed; no substitute AI answer recorded")
            answer = read(root / "answer.json")
            validate(answer, payload)
            write_new(dest, {"source": "codex-cli", "input_sha256": case["input_sha256"],
                             "answer": answer})
            done.append(case["case"])
        if len(done) >= limit:
            break
    return {"completed": done, "new_answers": len(done)}



CLOUD_SOURCE = "codex-cloud-imported"


def export_cloud(out, packet, case_name=None):
    """Transfer only anonymous inputs, never control.json or repository files."""
    cases = read(out / "control.json")["cases"]
    choices = [c for c in cases if
               (case_name is None or c["case"] == case_name)
               and not (out / "cloud-answers" / (c["case"] + ".json")).exists()]
    if not choices:
        raise ValueError("no matching unanswered cloud case")
    case = choices[0]
    payload = verified_input(out, case)
    if set(payload) != {"symbols", "past", "current_models"}:
        raise ValueError("unexpected blind payload fields")
    request = {
        "version": "meta-ai-cloud-v1",
        "input_sha256": case["input_sha256"],
        "instruction": PROMPT.replace("Read input.json.", "Read the input object in this request.")
            + " Return only a JSON object with input_sha256 (copy exactly) and answer (schema below).",
        "answer_schema": SCHEMA,
        "input": payload,
    }
    write_new(packet, request)
    return {"exported": 1, "packet": str(packet), "input_sha256": case["input_sha256"]}


def import_cloud(out, response_path, task_ref):
    """Validate a manually transferred answer; do not imply authenticated provenance."""
    if not task_ref or not task_ref.strip() or len(task_ref) > 1000:
        raise ValueError("provide the cloud task reference for manual audit")
    response = read(response_path)
    if not isinstance(response, dict) or set(response) != {"input_sha256", "answer"}:
        raise ValueError("cloud response must contain only input_sha256 and answer")
    cases = [c for c in read(out / "control.json")["cases"]
             if c["input_sha256"] == response["input_sha256"]]
    if len(cases) != 1:
        raise ValueError("unknown or ambiguous input hash")
    case = cases[0]
    validate(response["answer"], verified_input(out, case))
    dest = out / "cloud-answers" / (case["case"] + ".json")
    write_new(dest, {"source": CLOUD_SOURCE, "input_sha256": case["input_sha256"],
                     "answer": response["answer"], "task_ref": task_ref.strip(),
                     "provenance": "operator-supplied; not independently authenticated"})
    return {"imported": 1, "source": CLOUD_SOURCE, "provenance_verified": False}


def cloud_selftest():
    """Synthetic transfer tests only; never contact a model."""
    import unittest

    class CloudTests(unittest.TestCase):
        def test_transfer_and_source_separation(self):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                out = root / "evaluation"
                payload = {"symbols": CODES, "past": [], "current_models": {"v7": CODES[:6]}}
                case = {"case": "case-001", "issue": 2026001,
                        "input_sha256": digest(payload), "actual": CODES[0],
                        "baseline_a_hit": 1, "baseline_b_hit": 0}
                write_new(out / "inputs" / "case-001.json", payload)
                write_new(out / "control.json", {"cases": [case]})
                packet = root / "request.json"
                export_cloud(out, packet)
                request = read(packet)
                self.assertEqual(request["input"], payload)
                self.assertNotIn("2026001", canonical(request))
                self.assertNotIn("baseline_a_hit", canonical(request))
                self.assertNotIn("control.json", canonical(request))
                answer = {"a_model": "v7", "a_direction": "positive",
                          "b_six": CODES[:6], "reason": "synthetic test"}
                bad = root / "bad.json"
                write_new(bad, {"input_sha256": "wrong", "answer": answer})
                with self.assertRaises(ValueError):
                    import_cloud(out, bad, "synthetic")
                invalid = root / "invalid.json"
                write_new(invalid, {"input_sha256": digest(payload),
                                    "answer": {**answer, "b_six": [CODES[0]] * 6}})
                with self.assertRaises(ValueError):
                    import_cloud(out, invalid, "synthetic")
                response = root / "response.json"
                write_new(response, {"input_sha256": digest(payload), "answer": answer})
                import_cloud(out, response, "synthetic")
                self.assertEqual(score(out)["ai_completed"], 0)
                self.assertEqual(score(out, CLOUD_SOURCE)["ai_completed"], 1)
                self.assertEqual(score(out, CLOUD_SOURCE)["ai_a"]["hits"], 1)
                self.assertFalse(score(out, CLOUD_SOURCE)["provenance_verified"])
                with self.assertRaises(FileExistsError):
                    import_cloud(out, response, "synthetic")

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CloudTests)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)


def metrics(hits):
    n, k = len(hits), sum(hits)
    if not n:
        return {"n": 0, "hits": 0, "rate": None, "wilson95": None, "p_one_sided_vs_half": None}
    p = k/n
    z = 1.95996398454
    center = (p + z*z/(2*n))/(1+z*z/n)
    half = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))/(1+z*z/n)
    return {"n": n, "hits": k, "rate": p,
            "wilson95": [max(0., center-half), min(1., center+half)],
            "p_one_sided_vs_half": sum(math.comb(n, i) for i in range(k, n+1))/2**n}


def score(out, source="codex-cli"):
    if source not in ("codex-cli", CLOUD_SOURCE):
        raise ValueError("unsupported answer source")
    answer_dir = "answers" if source == "codex-cli" else "cloud-answers"
    cases = read(out / "control.json")["cases"]
    a, b, ba, bb = [], [], [], []
    for case in cases:
        payload = verified_input(out, case)
        dest = out / answer_dir / (case["case"] + ".json")
        if not dest.exists():
            continue
        saved = read(dest)
        if saved.get("source") != source or saved.get("input_sha256") != case["input_sha256"]:
            raise ValueError("unverified answer")
        aa, bs = validate(saved["answer"], payload)
        a.append(int(case["actual"] in aa))
        b.append(int(case["actual"] in bs))
        ba.append(case["baseline_a_hit"])
        bb.append(case["baseline_b_hit"])
    def paired(ai, base):
        return {"ai_only_hit": sum(x > y for x,y in zip(ai,base)),
                "baseline_only_hit": sum(x < y for x,y in zip(ai,base))}
    return {"planned_cases": len(cases), "ai_completed": len(a),
            "answer_source": source, "provenance_verified": False if source == CLOUD_SOURCE else None,
            "random_reference": 0.5, "ai_a": metrics(a), "ai_b": metrics(b),
            "baseline_a_all": metrics([c["baseline_a_hit"] for c in cases]),
            "baseline_b_all": metrics([c["baseline_b_hit"] for c in cases]),
            "baseline_a_matched": metrics(ba), "baseline_b_matched": metrics(bb),
            "paired_a": paired(a,ba), "paired_b": paired(b,bb),
            "warning": "Retrospective exploration only; confirm on prospectively frozen independent cases."}


def selftest():
    import unittest
    class LabTests(unittest.TestCase):
        def test_blind_cutoff(self):
            t = "2026-01-01T21:30:00+08:00"
            p = "2026-01-01T20:00:00+08:00"
            groups = {2026001: [[2026001, "v7", Z[:6], Z[0], t, p, p]],
                      2026002: [[2026002, "v7", Z[:6], Z[1], t, p, p]]}
            cutoff = datetime.fromisoformat("2026-01-02T20:40:00+08:00")
            payload, mapping = case_payload(groups, 2026002, {"v7": Z[:6]}, "test", cutoff)
            self.assertEqual(len(payload["past"]), 1)
            self.assertEqual(payload["past"][0]["actual"], mapping[Z[0]])
            self.assertNotIn("2026002", canonical(payload))
            self.assertNotIn("2026-", canonical(payload))
            self.assertEqual(set(payload), {"symbols", "past", "current_models"})
            answer = dict(a_model="v7", a_direction="reverse", b_six=CODES[:6], reason="test")
            a,b = validate(answer,payload)
            self.assertEqual(set(a), set(CODES)-set(payload["current_models"]["v7"]))
            self.assertEqual(b,CODES[:6])
            with self.assertRaises(ValueError):
                validate({**answer,"b_six":[CODES[0]]*6},payload)
        def test_empty_metrics(self):
            self.assertIsNone(metrics([])["rate"])
            self.assertEqual(metrics([1,0])["rate"],0.5)
        def test_no_overwrite(self):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"x.json"
                write_new(p,{"a":1})
                with self.assertRaises(FileExistsError):
                    write_new(p,{"a":2})
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(LabTests)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare","infer","score","selftest","cloud-export","cloud-import"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--case")
    parser.add_argument("--task-ref")
    parser.add_argument("--source", choices=["codex-cli", CLOUD_SOURCE], default="codex-cli")
    args = parser.parse_args()
    if args.action == "selftest":
        selftest()
        cloud_selftest()
        return
    if not args.out:
        parser.error("--out is required")
    # Keep every experimental artifact outside the repository checkout.
    out = args.out.resolve()
    repo = Path(__file__).resolve().parents[1]
    if out == repo or repo in out.parents:
        parser.error("--out must be outside the repository")
    if args.action == "prepare":
        result = prepare(out,args.count,os.urandom(32).hex())
    elif args.action == "infer":
        result = infer(out,args.limit)
    elif args.action in ("cloud-export", "cloud-import"):
        if not args.packet:
            parser.error("--packet is required")
        packet = args.packet.resolve()
        if packet == repo or repo in packet.parents:
            parser.error("--packet must be outside the repository")
        if args.action == "cloud-export":
            result = export_cloud(out, packet, args.case)
        else:
            result = import_cloud(out, packet, args.task_ref)
    else:
        result = score(out, args.source)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
