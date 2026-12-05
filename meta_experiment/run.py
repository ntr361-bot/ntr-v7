"""Isolated META journal and adapters for official daily data and unified receipts."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
from math import comb

from engine import CUTOFF, Z, bootstrap, decision, replay, stats
from dual import dual_decision, track_stats
from codex_advisor import advise

BJ = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def timestamp(value):
    t = datetime.fromisoformat(value)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def persist(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp = Path(f.name)
        f.write(json.dumps(obj,ensure_ascii=False,indent=2).encode())
        f.flush()
        os.fsync(f.fileno())
    try:
        os.link(tmp,path)
    except FileExistsError:
        pass
    finally:
        tmp.unlink()
    return read(path)


def collect(root, issue, now):
    daily = read(root/f'site/data/daily-records/{issue}.json')
    if int(daily['issue'])!=issue or int(daily['source_issue'])>=issue or daily['status']!='success' or daily['verification'].get('actual_zodiac'):
        raise ValueError('无有效开奖前日报')
    active = {}
    if timestamp(daily['generated_at'])<=now:
        ai = daily['ai_zodiac']
        all_history = next((ai[key] for key in ('v65_all', 'v65-all', 'all', '0') if key in ai), None)
        if all_history:
            active['v65-all'] = ''.join(all_history['top6'])
        if daily.get('comprehensive_score'):
            active['comprehensive'] = ''.join(v['zodiac'] for v in daily['comprehensive_score'][:6])
    runtime = read(root/'site/data/runtime-state.json')
    for r in runtime['predictions']:
        if int(r['issue'])!=issue or r.get('actualZodiac') or timestamp(r['predictTime'])>now:
            continue
        key = (r['modelVersion'],r['analysisPeriods'])
        m = {('v7',7000):'v7',('V7',7000):'v7',('AI生肖预测 V7',7000):'v7',
             ('v7_auto',7250):'v7-auto',('V7 AutoLearning',7250):'v7-auto'}.get(key)
        if m:
            six = ''.join(r['top6Zodiac'].split(','))
            if m in active and active[m]!=six:
                raise ValueError('冲突的V7记录')
            active[m] = six
    for folder,m in [('archive','forum-observer'),('forum49','forum49')]:
        p = root/f'forum-observer/{folder}/issues/{issue}/snapshot.json'
        if p.exists():
            snap = read(p)
            digest = snap.pop('digest')
            if hashlib.sha256(json.dumps(snap,ensure_ascii=False,sort_keys=True).encode()).hexdigest()!=digest:
                raise ValueError('论坛快照摘要不符')
            if int(snap['issue'])==issue and timestamp(snap['frozen_at'])<=now:
                active[m] = ''.join(snap['top6'])
    return active


def history_groups(store, issue):
    groups = bootstrap()
    for p in sorted(store.glob('*/settled.json')):
        i = int(p.parent.name)
        if i>=issue or i in groups:
            continue
        rec = read(p)
        frozen = read(p.with_name('frozen.json'))
        groups[i] = [[i,m,r['top6'],rec['actual']] for m,r in frozen['models'].items() if r['top6']]
    return groups


def history(store, issue):
    return replay(history_groups(store,issue),issue)


def formal_pair_review(issue, report, forecasts, history):
    """Reconsider the formal A track using only paired, previously settled data."""
    if report['codex']['state'] == 'used':
        return report  # Do not intercept an explicitly enabled external advisor.
    track = report['tracks']['model']
    baseline = track['strategy']
    model, side = baseline.split('/')
    baseline_positive = side == '1'
    available = {
        key: six for key, six in forecasts.items()
        if key.split('/')[0] in report['models']
        and report['models'][key.split('/')[0]]['top6']
    }

    def hit(m, positive, as_of):
        value = history[m].get(as_of)
        return None if value is None else int(bool(value) == positive)

    def streak(before):
        # Never bridge a gap; distinguish the first three hits from longer streaks.
        count = 0
        while count < 4 and hit(model, baseline_positive, before-count-1) == 1:
            count += 1
        if count == 3 and hit(model, baseline_positive, before-4) is None:
            return None  # At least three, exact streak length is not observable.
        return count

    cohort = streak(issue)
    triggered = cohort is None or cohort >= 3
    candidates = []
    for key, six in sorted(available.items()):
        if key == baseline or set(six) == set(available[baseline]):
            continue
        alt, side = key.split('/')
        positive = side == '1'
        periods = sorted(i for i in history[model].keys() & history[alt].keys() if i < issue)
        if cohort is None:
            periods = []
        elif triggered:
            same = [i for i in periods if streak(i) == cohort]
            # Avoid reusing substantially overlapping run windows for longer streaks.
            periods = []
            for i in same:
                if not periods or i - periods[-1] > cohort:
                    periods.append(i)
        periods = periods[-30:]
        pairs = [(hit(model, baseline_positive, i), hit(alt, positive, i)) for i in periods]
        extra = pairs.count((0, 1))
        lost = pairs.count((1, 0))
        n = extra + lost
        # One-sided exact paired test; a short or tied record cannot switch.
        probability = sum(comb(n, i) for i in range(extra, n+1)) / (2**n) if n else 1.
        candidates.append(dict(
            strategy=key, paired=len(periods), last_paired_issue=periods[-1] if periods else None,
            extra_hits=extra, lost_hits=lost, probability=probability,
            added=''.join(z for z in six if z not in available[baseline]),
            omitted=''.join(z for z in available[baseline] if z not in six)))

    for row in candidates:
        row['adjusted_probability'] = min(1., row['probability'] * len(candidates))
        row['supported'] = (row['extra_hits'] > row['lost_hits']
                            and row['extra_hits'] + row['lost_hits'] >= 12
                            and row['adjusted_probability'] <= .05)
    candidates.sort(key=lambda r: (
        not r['supported'], -report['lower_bounds'][r['strategy']], r['strategy']))
    rival = candidates[0] if candidates else None
    selected = rival['strategy'] if rival and rival['supported'] else baseline
    status = 'switch_supported' if selected != baseline else 'no_clear_edge'
    signal = {None: '前三期连续命中，但此前资料缺失',
              3: '刚达到三连中，按相似历史逐期比较',
              4: '至少四连中，按同类不重叠历史逐期比较'}.get(cohort, '最近同期逐期比较')
    if rival:
        reason = (f"{signal}；替代 {rival['strategy']} 多中 {rival['extra_hits']}、"
                  f"换丢 {rival['lost_hits']}（同场 {rival['paired']} 期）；"
                  + ('同场证据支持切换。' if status == 'switch_supported'
                     else '无明确优势，保留基准，不视为高信心。'))
    else:
        reason = f'{signal}；没有推荐有差异的有效候选，保留基准。'
    track['decision_review'] = dict(version='formal-paired-v1', status=status,
        signal={None:'prior_streak_length_unknown', 3:'prior_three_hits',
                4:'prior_four_or_more_hits'}.get(cohort, 'matched_recent'),
        baseline=baseline, selected=selected, comparison=rival, candidates=candidates,
        baseline_top6=available[baseline], reason=reason)
    track['basis'] = reason
    if selected != baseline:
        m, d = selected.split('/')
        track.update(strategy=selected, model=m, direction='正' if d=='1' else '反',
                     top6=available[selected], original_top6=report['models'][m]['top6'],
                     lower_bound=report['lower_bounds'][selected],
                     samples=report['candidate_samples'][selected])
    return report


def freeze(root,store,issue):
    path = store/str(issue)/'frozen.json'
    if path.exists():
        record = read(path)
        if record.get('schema_version') != 2:
            raise ValueError('旧版META已退役，历史档案只读')
        return record
    now = datetime.now(BJ)
    deadline = now.replace(hour=21,minute=30,second=0,microsecond=0)
    if issue!=int(now.strftime('%Y%j')) or now>deadline:
        raise ValueError('期号或开奖前冻结窗口不符')
    if (root/f'site/data/settlement/issues/{issue}.json').exists() and read(root/f'site/data/settlement/issues/{issue}.json').get('draw_confirmed'):
        raise ValueError('已开奖')
    h,p,_ = history(store,issue)
    cutoff = now.replace(**CUTOFF)
    if now < cutoff:
        raise ValueError('尚未到20:40决策时点')
    revision = subprocess.check_output(['git','rev-list','--first-parent','-1','--before='+cutoff.isoformat(),'HEAD'],cwd=root,text=True).strip()
    if not revision:
        raise ValueError('无法核实截止时的仓库版本')
    with tempfile.TemporaryDirectory() as tmp:
        selected = Path(tmp)
        paths = [f'site/data/daily-records/{issue}.json','site/data/runtime-state.json']
        paths.extend(f'forum-observer/{folder}/issues/{issue}/snapshot.json' for folder in ('archive','forum49'))
        for name in paths:
            result = subprocess.run(['git','show',f'{revision}:{name}'],cwd=root,capture_output=True)
            if result.returncode and name in paths[:2]:
                raise ValueError('缺少必要的源文件 '+name)
            if not result.returncode:
                dest = selected/name
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(result.stdout)
        active = collect(selected,issue,cutoff)
        sys.path.insert(0,str(ROOT/'forum-observer'))
        from forum_observer import collection_result
        for folder,m in [('archive','forum-observer'),('forum49','forum49')]:
            if str(issue)>=collection_result.FIRST_ISSUE:
                rec = collection_result.latest(root,root/f'forum-observer/{folder}/issues/{issue}',cutoff)
                if rec:
                    active[m] = ''.join(rec['top6'])
        policy = read(ROOT/'meta_experiment/active-policy.json')
        if policy['strategy'] != 'dual-track':
            raise ValueError('Unknown active META policy')
        report,forecasts = dual_decision(issue,active,h,p,advisor=advise)
        formal_pair_review(issue, report, forecasts, h)
        report['policy_version'] = policy['version']
    report.update(source_commit=revision,input_cutoff=cutoff.isoformat())
    end = datetime.now(BJ)
    if end>deadline:
        raise ValueError('错过冻结截止时间')
    report.update(generated_at=now.isoformat(),frozen_at=end.isoformat())
    return persist(path,report)


def settle(root,store,issue,*,confirmed_actual=None):
    folder = store/str(issue)
    path = folder/'settled.json'
    frozen = read(folder/'frozen.json')
    if frozen.get('schema_version') != 2:
        raise ValueError('旧版META已退役，历史档案只读')
    if confirmed_actual is None:
        receipt = read(root/f'site/data/settlement/issues/{issue}.json')
        actuals = {r['actual'] for r in receipt['models'] if r['state']=='settled' and r.get('actual')}
        if int(receipt['issue'])!=issue or not receipt['draw_confirmed'] or len(actuals)!=1:
            raise ValueError('统一结算回执未确认或开奖结果不一致')
        actual, = actuals
    else:
        actual = confirmed_actual
    if actual not in list(Z):
        raise ValueError('开奖生肖无效')
    if path.exists():
        old = read(path)
        if old['actual']!=actual:
            raise ValueError('已结算结果冲突')
        return old
    prior = [read(p) for p in sorted(store.glob('*/settled.json')) if int(p.parent.name)<issue]
    prior = [r for r in prior if 'model' in r.get('tracks',{}) and 'meta' in r.get('tracks',{})]
    hits = {int(r['issue']):r['tracks']['meta']['hit'] for r in prior}
    hit = int(actual in frozen['top6'])
    run = 1
    while hits.get(issue-run)==hit:
        run += 1
    result=dict(issue=issue,actual=actual,hit=hit,reverse_hit=1-hit,hit_run=run if hit else 0,
                miss_run=run if not hit else 0,settled_at=datetime.now(BJ).isoformat(),
                version=frozen['version'],statistics=stats([hits[i] for i in sorted(hits)]+[hit]))
    if frozen.get('schema_version')==2:
        result['tracks']={}
        for name in ('model','meta'):
            value=int(actual in frozen['tracks'][name]['top6'])
            previous=[r['tracks'][name]['hit'] for r in prior if name in r.get('tracks',{})]
            result['tracks'][name]=dict(hit=value,statistics=track_stats(previous+[value]))
    return persist(path,result)


def evaluation(store):
    rows = [read(p) for p in sorted(store.glob('*/settled.json'))]
    rows = [r for r in rows if 'model' in r.get('tracks',{}) and 'meta' in r.get('tracks',{})]
    comparisons = {}
    for r in rows:
        f = read(store/str(r['issue'])/'frozen.json')
        for m,v in f['models'].items():
            if v['top6']:
                comparisons.setdefault(m,[]).append((r['hit'],int(r['actual'] in v['top6'])))
    return dict(meta=stats([r['hit'] for r in rows]),matched={m:dict(meta=stats([a for a,b in pairs]),
                model=stats([b for a,b in pairs])) for m,pairs in comparisons.items()},
                dual={name:track_stats([r['tracks'][name]['hit'] for r in rows if name in r.get('tracks',{})])
                      for name in ('model','meta')})

def journal_index(store):
    rows=[]
    for path in sorted(store.glob('*/frozen.json'),reverse=True):
        record=read(path)
        if record.get('schema_version')!=2:
            continue
        receipt=path.with_name('settled.json')
        settled=read(receipt) if receipt.exists() else {}
        rows.append(dict(issue=record['issue'],tracks=record['tracks'],codex=record.get('codex',{}),
                         actual=settled.get('actual'),settlement=settled.get('tracks',{})))
    return dict(schema_version=2,rows=rows,statistics=evaluation(store)['dual'])


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=['freeze','settle','evaluate','index'])
    parser.add_argument('--issue',type=int,default=int(datetime.now(BJ).strftime('%Y%j')))
    parser.add_argument('--store',type=Path,required=True)
    args = parser.parse_args()
    if args.action=='evaluate':
        result = evaluation(args.store)
    elif args.action=='index':
        result = journal_index(args.store)
    else:
        result = (freeze if args.action=='freeze' else settle)(ROOT,args.store,args.issue)
    print(json.dumps(result,ensure_ascii=False,indent=2))
