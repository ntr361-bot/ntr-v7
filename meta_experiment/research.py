"""Compare a declarative strategy to comprehensive reverse on matched draws."""
import argparse
import json
from pathlib import Path

from engine import MODELS, complement, stats
from run import ROOT, history_groups, read


def choose(rule, active, past):
    model = rule['model']
    streak = rule['streak']
    hits = list(past.get(model, {}).values())
    if model in active and len(hits) >= streak and hits[-streak:] == [rule['previous_hit']] * streak:
        return model, rule['direction']
    return 'comprehensive', -1


def validate(rule):
    if (rule['model'] not in MODELS or rule['streak'] not in range(1, 6)
            or rule['previous_hit'] not in (0, 1) or rule['direction'] not in (-1, 1)):
        raise ValueError('Invalid strategy parameters')


def evaluate(groups, rule):
    validate(rule)
    past = {}
    rows = []
    for issue, group in sorted(groups.items()):
        active = {r[1]: r[2] for r in group}
        actual, = {r[3] for r in group}
        model, direction = choose(rule, active, past)
        if 'comprehensive' in active:
            six = active[model]
            selected = six if direction == 1 else complement(six)
            baseline = complement(active['comprehensive'])
            rows.append((issue, int(actual in selected), int(actual in baseline),
                         (model, direction) != ('comprehensive', -1)))
        for key, six in active.items():
            past.setdefault(key, {})[issue] = int(actual in six)
    result = {}
    for label, block in [('discovery', rows[:98]), ('validation', rows[98:])]:
        result[label] = dict(candidate=stats([r[1] for r in block]),
                             baseline=stats([r[2] for r in block]),
                             switches=sum(r[3] for r in block),
                             first=block[0][0] if block else None,
                             last=block[-1][0] if block else None)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--store', type=Path, default=ROOT/'meta_experiment/journal')
    parser.add_argument('--export', action='store_true')
    parser.add_argument('--rule', type=Path)
    args = parser.parse_args()
    groups = history_groups(args.store, 9999999)
    if args.rule:
        result = evaluate(groups, read(args.rule))
    elif args.export:
        result = groups
    else:
        parser.error('use --export or --rule')
    print(json.dumps(result, ensure_ascii=False, indent=2))
