"""Compare a declarative strategy against matched historical controls."""
import argparse
import json
from pathlib import Path

from engine import MODELS, complement, replay, stats


def choose(rule, active, past):
    model = rule['model']
    streak = rule['streak']
    hits = list(past.get(model, {}).values())
    if model in active and len(hits) >= streak and hits[-streak:] == [rule['previous_hit']] * streak:
        return model, rule['direction']
    return None


def validate(rule):
    if (rule['model'] not in MODELS or rule['streak'] not in range(1, 6)
            or rule['previous_hit'] not in (0, 1) or rule['direction'] not in (-1, 1)):
        raise ValueError('Invalid strategy parameters')


def evaluate(groups, rule):
    validate(rule)
    _, _, trials = replay(groups, 9999999)
    incumbent = {trial[0]: trial[-1] for trial in trials}
    past = {}
    rows = []
    for issue, group in sorted(groups.items()):
        actual, = {r[3] for r in group}
        active = {r[1]: r[2] for r in group}
        selected = choose(rule, active, past)
        fixed = {(m, direction): int((actual in six) == (direction == 1))
                 for m, six in active.items() for direction in (1, -1)}
        candidate = fixed[selected] if selected else incumbent[issue]
        rows.append((issue, candidate, incumbent[issue], selected, fixed))
        for model, six in active.items():
            past.setdefault(model, {})[issue] = int(actual in six)

    # Fix the historical boundary by issue so late publications cannot shift it.
    discovery = [r for r in rows if r[0] < 2026305]
    sources = [(m, d) for m in MODELS for d in (1, -1)]
    eligible = {}
    for source in sources:
        hits = [r[4][source] for r in discovery if source in r[4]]
        if len(hits) >= 20:
            eligible[source] = (sum(hits) / len(hits), len(hits))
    fixed_choice = max(eligible, key=eligible.get, default=None)
    result = {}
    for label, block in [('discovery', discovery),
                         ('historical_review', [r for r in rows if r[0] >= 2026305])]:
        summary = dict(first=block[0][0] if block else None, last=block[-1][0] if block else None)
        for scope, sample in [('all', block), ('triggered', [r for r in block if r[3]])]:
            comparison = dict(candidate=stats([r[1] for r in sample]),
                              existing_meta=stats([r[2] for r in sample]))
            for name, source in [('comprehensive_reverse', ('comprehensive', -1)),
                                 ('discovery_fixed', fixed_choice)]:
                matched = [r for r in sample if source in r[4]]
                comparison[name] = dict(source=source,
                                        candidate=stats([r[1] for r in matched]),
                                        control=stats([r[4][source] for r in matched]))
            summary[scope] = comparison
        result[label] = summary
    return result


if __name__ == '__main__':
    from run import ROOT, history_groups, read

    parser = argparse.ArgumentParser()
    parser.add_argument('--store', type=Path, default=ROOT/'meta_experiment/journal')
    parser.add_argument('--export', action='store_true')
    parser.add_argument('--dual', action='store_true')
    parser.add_argument('--rule', type=Path)
    args = parser.parse_args()
    groups = history_groups(args.store, 9999999)
    if args.dual:
        from dual import dual_replay, track_stats
        rows = dual_replay(groups)
        result = dict(rows=rows, model=track_stats([r['model_hit'] for r in rows]), meta=track_stats([r['meta_hit'] for r in rows]))
    elif args.rule:
        result = evaluate(groups, read(args.rule))
    elif args.export:
        result = groups
    else:
        parser.error('use --export or --rule')
    print(json.dumps(result, ensure_ascii=False, indent=2))
