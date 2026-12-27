"""Isolated META journal and adapters for official daily data and unified receipts."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import re
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

from engine import CUTOFF, Z, bootstrap, decision, replay, stats
from cutoff_policy import ACTUAL_START_MODE, FIRST_ACTUAL_START_ISSUE, FIRST_EARLY_ISSUE, prospective_minute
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


def pin_inputs(root, store, issue, started_at=None, revision=None):
    """Keep the first real start and source revision across job and push retries."""
    if issue < FIRST_ACTUAL_START_ISSUE:
        raise ValueError('历史期不使用运行时取数')
    path = store/str(issue)/'inputs.json'
    if path.exists():
        row = read(path)
    else:
        now = datetime.now(BJ)
        start = timestamp(started_at) if started_at else now
        rev = revision or subprocess.check_output(['git','rev-parse','HEAD'], cwd=root, text=True).strip()
        row = dict(issue=issue, input_snapshot_mode=ACTUAL_START_MODE, input_cutoff=start.isoformat(),
                   source_commit=rev)
    now = datetime.now(BJ)
    cutoff = timestamp(row['input_cutoff']).astimezone(BJ)
    floor = now.replace(hour=20, minute=prospective_minute(issue), second=0, microsecond=0)
    deadline = now.replace(hour=21, minute=30, second=0, microsecond=0)
    if (row.get('issue') != issue or row.get('input_snapshot_mode') != ACTUAL_START_MODE
            or issue != int(now.strftime('%Y%j')) or not floor <= cutoff <= now < deadline
            or not re.fullmatch(r'[0-9a-f]{40}', row.get('source_commit',''))):
        raise ValueError('首次取数时点或来源无效')
    sha = row['source_commit']
    subprocess.run(['git','merge-base','--is-ancestor',sha,'HEAD'], cwd=root, check=True)
    stamp = subprocess.check_output(['git','show','-s','--format=%cI',sha], cwd=root,text=True).strip()
    if timestamp(stamp) > cutoff:
        raise ValueError('来源提交晚于首次取数时点')
    receipt = root/f'site/data/settlement/issues/{issue}.json'
    if receipt.exists() and read(receipt).get('draw_confirmed'):
        raise ValueError('已开奖')
    if not path.exists():
        for source in (f'site/data/daily-records/{issue}.json','site/data/runtime-state.json'):
            try:
                subprocess.run(['git','cat-file','-e',f'{sha}:{source}'],cwd=root,check=True,capture_output=True)
            except subprocess.CalledProcessError as error:
                raise ValueError('首次启动尚缺必要来源 '+source) from error
    return persist(path,row)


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
    pin = pin_inputs(root,store,issue) if issue >= FIRST_ACTUAL_START_ISSUE else None
    if pin:
        cutoff, revision = timestamp(pin['input_cutoff']), pin['source_commit']
    else:
        cutoff = now.replace(**{**CUTOFF, "minute": prospective_minute(issue)})
        if now < cutoff:
            raise ValueError(f"尚未到{cutoff:%H:%M}决策时点")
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
        history_store = store
        if pin:
            history_store = selected/'meta_experiment/journal'
            for name in subprocess.check_output(['git','ls-tree','-r','--name-only',revision,
                    '--','meta_experiment/journal'],cwd=root,text=True).splitlines():
                if not re.fullmatch(r'meta_experiment/journal/\d{7}/(?:settled|frozen)\.json',name):
                    continue
                dst = selected/name
                dst.parent.mkdir(parents=True,exist_ok=True)
                dst.write_bytes(subprocess.check_output(['git','show',f'{revision}:{name}'],cwd=root))
        h,p,_ = history(history_store,issue)
        active = collect(selected,issue,cutoff)
        sys.path.insert(0,str(ROOT/'forum-observer'))
        from forum_observer import collection_result
        for folder,m in [('archive','forum-observer'),('forum49','forum49')]:
            if str(issue)>=collection_result.FIRST_ISSUE:
                rec = collection_result.latest(root,root/f'forum-observer/{folder}/issues/{issue}',cutoff,
                                               **({'revision': revision} if pin else {}))
                if rec:
                    active[m] = ''.join(rec['top6'])
        policy = read(ROOT/'meta_experiment/active-policy.json')
        if policy['strategy'] != 'dual-track':
            raise ValueError('Unknown active META policy')
        report,forecasts = dual_decision(issue,active,h,p,advisor=advise)
        report['policy_version'] = policy['version']
    report.update(source_commit=revision,input_cutoff=cutoff.isoformat())
    if pin:
        report['input_snapshot_mode'] = ACTUAL_START_MODE
    if issue >= FIRST_EARLY_ISSUE:
        report["missing_at_cutoff"] = [m for m in ("forum49", "forum-observer") if m not in active]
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
    parser.add_argument('action',choices=['pin','freeze','settle','evaluate','index'])
    parser.add_argument('--issue',type=int,default=int(datetime.now(BJ).strftime('%Y%j')))
    parser.add_argument('--store',type=Path,required=True)
    parser.add_argument('--started-at')
    parser.add_argument('--source-commit')
    args = parser.parse_args()
    try:
        if args.action=='pin':
            result = pin_inputs(ROOT,args.store,args.issue,args.started_at,args.source_commit)
        elif args.action=='evaluate':
            result = evaluation(args.store)
        elif args.action=='index':
            result = journal_index(args.store)
        else:
            result = (freeze if args.action=='freeze' else settle)(ROOT,args.store,args.issue)
    except ValueError as error:
        # GitHub may deliver the optional schedule backup hours late (observed
        # outside the 20:30-21:30 Beijing window). The ledger Worker dispatches
        # the authoritative run via workflow_dispatch, so a delayed backup must
        # not turn into a red scheduled run: skip only that event kind.
        if os.environ.get('GITHUB_EVENT_NAME')=='schedule' and args.action in ('pin','freeze'):
            print(f'::notice::Scheduled META backup skipped outside its valid window: {error}')
            raise SystemExit(0)
        raise
    print(json.dumps(result,ensure_ascii=False,indent=2))

