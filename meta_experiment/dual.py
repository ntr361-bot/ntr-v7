"""META v2: independent single-source and multi-source experimental tracks."""
import hashlib
from collections import defaultdict
from engine import MODELS, Z, complement, correlations, decision, stats, candidate_weights

VERSION = 'meta-2-dual-2040'

def valid_six(six):
    return isinstance(six, str) and len(six)==6 and len(set(six)&set(Z))==6

def options(report, forecasts):
    active = {m:r['top6'] for m,r in report['models'].items() if r['top6']}
    singles = {k:v for k,v in forecasts.items() if k.split('/')[0] in active}
    combined = {k:v for k,v in forecasts.items() if k.startswith('combine/')}
    mixed_count = sum(
        1 for m in active
        if any(isinstance(s,dict) and s.get('positive') is not None
               for s in report['models'][m]['history'].values())
        and abs(sum(s['positive'] for s in report['models'][m]['history'].values()
                    if isinstance(s,dict) and s.get('positive') is not None) /
                max(1,sum(isinstance(s,dict) and s.get('positive') is not None
                          for s in report['models'][m]['history'].values()))-.5)>1e-12)
    if 'mixed' in forecasts and mixed_count >= 2:
        combined['mixed'] = forecasts['mixed']
    if len(active)<2 or not singles or not combined:
        raise ValueError('双轨需要至少两个有效正式模型')
    return singles, combined

def ranked_choice(issue, candidates, evidence):
    return min(candidates,key=lambda k:(-evidence[k],
                hashlib.sha256(f'{VERSION}/{issue}/{k}'.encode()).hexdigest()))

def dual_decision(issue, active, history, performance, advisor=None):
    report, forecasts = decision(issue, active, history, performance)
    singles, combined = options(report, forecasts)
    a = ranked_choice(issue,singles,report['lower_bounds'])
    b = ranked_choice(issue,combined,report['lower_bounds'])
    baseline = dict(model_strategy=a, meta_strategy=b)
    ai = {'state':'disabled','reason':'未启用Codex'}
    if advisor is not None:
        # Advisor receives only the immutable cutoff inputs, never actual outcomes.
        ai = advisor(issue, report, singles, combined)
        if ai.get('state')=='used':
            if ai.get('model_strategy') not in singles or ai.get('meta_strategy') not in combined:
                ai = {'state':'invalid','reason':'候选策略不合法，使用确定性兜底'}
            else:
                a,b = ai['model_strategy'],ai['meta_strategy']
    model, direction = a.split('/')
    track_a = dict(strategy=a,model=model,direction='正' if direction=='1' else '反',
                   top6=singles[a],original_top6=active[model],
                   basis='单模型正反向候选独立选择',lower_bound=report['lower_bounds'][a],
                   samples=report['candidate_samples'][a])
    track_b = dict(strategy=b,top6=combined[b],
                   basis='多模型综合候选独立选择',lower_bound=report['lower_bounds'][b],
                   samples=report['candidate_samples'][b])
    profiles = {m:r['history'] for m,r in report['models'].items()}
    weights = candidate_weights(active,profiles,report['pairwise'])[b]
    total = sum(map(abs,weights.values()))
    track_b['sources'] = {
        m:dict(direction='正' if w>0 else '反',weight=abs(w)/total,
               original_top6=active[m],voted_top6=active[m] if w>0 else complement(active[m]))
        for m,w in weights.items()
    }
    track_b['zodiac_scores'] = {
        z:sum(abs(w) for m,w in weights.items()
              if z in (active[m] if w>0 else complement(active[m])))/total
        for z in Z
    }
    track_a['candidate_count'] = len(singles)
    track_b['candidate_count'] = len(combined)
    if not all(valid_six(t['top6']) for t in (track_a,track_b)):
        raise ValueError('双轨输出无效')
    report.update(version=VERSION, schema_version=2, top6=track_b['top6'],strategy=b,
                  tracks={'model':track_a,'meta':track_b},codex=ai,baseline=baseline,
                  basis='双轨独立候选池；确定性基线为最近30次样本外Wilson下界；Codex可在合法候选内独立选择')
    # The legacy sources field described the old single winner, not the new B track.
    report.pop('sources',None)
    return report,forecasts

def dual_replay(groups, before=9999999):
    history, performance = defaultdict(dict),defaultdict(list)
    rows=[]
    for issue,group in sorted(groups.items()):
        if issue>=before: break
        active={r[1]:r[2] for r in group if r[1] in MODELS}
        if not active:
            continue
        actual,={r[3] for r in group}
        if len(active)>=2:
            report,forecasts=dual_decision(issue,active,history,performance)
            rows.append(dict(issue=issue,actual=actual,tracks=report['tracks'],
                             model_hit=int(actual in report['tracks']['model']['top6']),
                             meta_hit=int(actual in report['tracks']['meta']['top6'])))
        else:
            _,forecasts=decision(issue,active,history,performance)
        for m,six in active.items():
            history[m][issue]=int(actual in six)
        for k,six in forecasts.items():
            performance[k].append(int(actual in six))
    return rows

def track_stats(hits):
    result=stats(hits)
    positions=[i for i,h in enumerate(hits) if h]
    result['max_hits']=stats([1-h for h in hits])['max_misses']
    result['mean_hit_interval']=(positions[-1]-positions[0])/(len(positions)-1) if len(positions)>1 else None
    return result
