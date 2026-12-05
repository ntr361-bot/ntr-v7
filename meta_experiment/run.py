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


def formal_b_review(report):
    """Test a B-only challenger with duplicate-looking current votes discounted."""
    if report['codex']['state'] == 'used':
        return report
    b = report['tracks']['meta']
    a = report['tracks']['model']
    baseline = b['top6']
    sources = b['sources']
    if not sources:
        return report
    # Merge connected sources with at least five shared picks in their voted direction.
    remaining = set(sources)
    groups = []
    while remaining:
        seed = min(remaining)
        remaining.remove(seed)
        group, pending = [seed], [seed]
        while pending:
            model = pending.pop()
            picks = set(sources[model]['voted_top6'])
            overlaps = sorted(m for m in remaining
                              if len(picks & set(sources[m]['voted_top6'])) >= 5)
            for m in overlaps:
                remaining.remove(m)
                group.append(m)
                pending.append(m)
        groups.append(sorted(group))

    evidence = {}
    scale = sum(max(sources[m]['weight'] for m in group) for group in groups)
    for z in Z:
        supporters = [[m for m in g if z in sources[m]['voted_top6']] for g in groups]
        opposing = [[m for m in g if z not in sources[m]['voted_top6']] for g in groups]
        # A cluster can contribute only its strongest supporting source, not multiple votes.
        adjusted = sum(max((sources[m]['weight'] for m in g), default=0.) for g in supporters)/scale
        evidence[z] = dict(adjusted=round(adjusted,12),
                           supporting_groups=[g for g in supporters if g],
                           opposing_groups=[g for g in opposing if g])
    priority = lambda z: (evidence[z]['adjusted'], len(evidence[z]['supporting_groups']))
    rank = sorted(Z, key=lambda z:(-priority(z)[0], -priority(z)[1],
                                  z not in baseline, baseline.find(z), Z.index(z)))
    proposal = ''.join(rank[:6])
    added = [z for z in proposal if z not in baseline]
    removed = sorted((z for z in baseline if z not in proposal), key=priority, reverse=True)
    contrasts = [
        dict(added=x, removed=y, added_evidence=evidence[x], removed_evidence=evidence[y])
        for x,y in zip(added, removed)
    ]
    # Require broader corroboration and higher vote weight after discounting redundancy.
    # Do not change a list just to look different from A or on tie breaks alone.
    replace = bool(contrasts) and all(
        priority(x)[0] > priority(y)[0] and priority(x)[1] > priority(y)[1]
        for x,y in zip(added,removed))
    chosen = proposal if replace else baseline
    b['decision_review'] = dict(
        version='formal-b-source-diversity-v1',
        status='diversified' if replace else 'no_clear_edge',
        baseline_top6=baseline, challenger_top6=proposal, source_groups=groups,
        source_group_count=len(groups), comparison=contrasts,
        boundary={z:evidence[z] for z in rank[5:7]},
        differs_from_a=dict(b_only=''.join(z for z in chosen if z not in a['top6']),
                            a_only=''.join(z for z in a['top6'] if z not in chosen)))
    if replace:
        b['baseline_zodiac_scores'] = b['zodiac_scores']
        b['zodiac_scores'] = {z:evidence[z]['adjusted'] for z in Z}
        b['top6'] = chosen
        b['basis'] = ('同向近重复来源不重复计为独立支持；'
                      f'换入{"、".join(added)}，换出{"、".join(removed)}。'
                      '分别核对每次取舍的来源，不把权重当命中概率。')
        report['top6'] = chosen
    else:
        b['basis'] = '核对了最接近入选边界的生肖及其来源；没有更充分的独立支持，保留原 B 组。'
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
        formal_b_review(report)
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
