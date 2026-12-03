"""Versioned prequential zodiac experiment. Each model casts at most one vote."""
import gzip
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime
from itertools import combinations, groupby
from pathlib import Path
from statistics import mean

Z = '鼠牛虎兔龙蛇马羊猴鸡狗猪'
MODELS = 'v65-all v7 v7-auto comprehensive forum-observer forum49'.split()
VERSION = 'meta-1-2040'
CUTOFF = dict(hour=20, minute=40, second=0, microsecond=0)
WINDOWS = (5, 10, 20, 30, 50, 100)


def stats(hits):
    def window(values):
        n = len(values)
        k = sum(values)
        return dict(n=n, hits=k, positive=k/n if n else None, reverse=(n-k)/n if n else None)

    result = {str(n): window(hits[-n:]) for n in WINDOWS}
    result['all'] = window(hits)
    runs = [(bit, len(list(group))) for bit, group in groupby(hits)]
    result['current_run'] = list(runs[-1]) if runs else None
    result['max_misses'] = max((n for bit, n in runs if not bit), default=0)
    result['trend10'] = mean(hits[-10:])-mean(hits[-20:-10]) if len(hits)>=20 else None
    return result


def complement(six):
    return ''.join(z for z in Z if z not in six)


def correlations(history, active):
    pairs = {}
    for a,b in combinations(sorted(active), 2):
        common = sorted(history[a].keys() & history[b].keys())[-30:]
        both = [(history[a][i],history[b][i]) for i in common]
        n = len(both)
        x = sum(r for r,s in both)
        y = sum(s for r,s in both)
        den = math.sqrt(x*(n-x)*y*(n-y))
        pairs[a+'|'+b] = dict(n=n, phi=(n*sum(r*s for r,s in both)-x*y)/den if den else None,
                               overlap=len(set(active[a]) & set(active[b]))/6)
    return pairs


def candidate_weights(active, profiles, pairs):
    candidates = {}
    for m in active:
        for direction in (1,-1):
            candidates[f'{m}/{direction}'] = {m:direction}
    for direction in (1,-1):
        candidates[f'combine/{direction}'] = {m:direction for m in active}
    mixed = {}
    for m in active:
        rates = [v['positive'] for v in profiles[m].values() if isinstance(v,dict) and v['positive'] is not None]
        if not rates:
            continue
        edge = 2*mean(rates)-1
        redundancy = sum(abs(p['phi'] or 0)*p['overlap'] for k,p in pairs.items() if m in k.split('|'))
        if abs(edge)>1e-12:
            mixed[m] = edge/(1+redundancy)
    if mixed:
        candidates['mixed'] = mixed

    return candidates


def decision(issue, active, history, performance):
    if not active or any(m not in MODELS or len(v)!=6 or len(set(v)&set(Z))!=6 for m,v in active.items()):
        raise ValueError('缺少有效六肖或模型标识异常')
    profiles = {m:stats(list(history[m].values())) for m in MODELS}
    pairs = correlations(history,active)
    candidates = candidate_weights(active, profiles, pairs)

    def tie(label):
        return hashlib.sha256(f'meta-1/{issue}/{label}'.encode()).hexdigest()

    forecasts = {}
    for label, weights in candidates.items():
        scores = dict.fromkeys(Z,0.)
        for m,w in weights.items():
            for z in (active[m] if w>0 else complement(active[m])):
                scores[z] += abs(w)
        forecasts[label] = ''.join(sorted(Z,key=lambda z:(-round(scores[z],12),tie(z)))[:6])
    evidence = {}
    for label in candidates:
        hits = performance[label][-30:]
        n = len(hits)
        # Wilson lower bound discounts short candidate histories symmetrically.
        p = mean(hits) if hits else 0
        evidence[label] = (p+1.96**2/(2*n)-1.96*math.sqrt(p*(1-p)/n+1.96**2/(4*n*n)))/(1+1.96**2/n) if n else 0
    chosen = min(candidates,key=lambda k:(-evidence[k],tie(k)))
    weights = candidates[chosen]
    total = sum(map(abs,weights.values()))
    report = dict(issue=issue,version=VERSION,top6=forecasts[chosen],strategy=chosen,
                  sources={m:dict(direction='正' if w>0 else '反',weight=abs(w)/total) for m,w in weights.items()},
                  models={m:dict(top6=active.get(m),history=profiles[m]) for m in MODELS},
                  pairwise=pairs, lower_bounds=evidence, candidate_samples={k:len(performance[k][-30:]) for k in candidates},
                  basis='按最近30次已结算候选策略样本外命中的Wilson下界选取；同分按期号和版本确定性打破',
                  evidence='证据不足，实验观察')
    return report, forecasts


def bootstrap():
    rows = json.loads(gzip.decompress(Path(__file__).with_name('history.json.gz').read_bytes()))
    groups = defaultdict(list)
    for row in rows:
        draw = datetime.fromisoformat(row[4])
        cutoff = draw.replace(**CUTOFF)
        if max(datetime.fromisoformat(row[5]),datetime.fromisoformat(row[6])) <= cutoff < draw:
            groups[row[0]].append(row)
    return groups


def replay(groups, before):
    history = defaultdict(dict)
    performance = defaultdict(list)
    trials = []
    for i,rows in sorted(groups.items()):
        if i>=before:
            break
        active = {r[1]:r[2] for r in rows if r[1] in MODELS}
        if not active:
            continue
        actual, = {r[3] for r in rows}
        report, forecasts = decision(i,active,history,performance)
        trials.append((i,report['strategy'],report['top6'],actual,int(actual in report['top6'])))
        for m,six in active.items():
            history[m][i] = int(actual in six)
        for k,six in forecasts.items():
            performance[k].append(int(actual in six))
    return history,performance,trials
