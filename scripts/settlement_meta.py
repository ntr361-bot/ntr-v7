"""Reconcile META from the same verified draw as the other models."""
import json
import subprocess
import sys
from pathlib import Path
from datetime import datetime
from forum_observer import cycle

FIRST='2026334'
DUAL_FIRST='2026335'
LABELS={'meta-legacy':'META 旧版单轨','meta-model':'META A组','meta-combined':'META B组'}

def expected(issue):
    if issue<FIRST: return ()
    return ('meta-legacy',) if issue<DUAL_FIRST else ('meta-model','meta-combined')

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def source_before_draw(root,path,when):
    revision=subprocess.check_output(['git','rev-list','--first-parent','-1','--before='+when.isoformat(),'HEAD'],cwd=root,text=True).strip()
    if not revision: raise ValueError('meta_pre_draw_commit_missing')
    result=subprocess.run(['git','show',revision+':'+path.relative_to(root).as_posix()],cwd=root,capture_output=True)
    if result.returncode or json.loads(result.stdout)!=read(path):
        raise ValueError('meta_not_provably_pre_draw')

def reconcile(root,target,draws,conflicts,*,apply):
    root=Path(root)
    store=root/'meta_experiment/journal'
    # Import the established META settlement engine, never invoke forecast.
    code_root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(code_root/'meta_experiment'))
    sys.path.insert(0,str(code_root))
    from meta_experiment import run as meta_run
    results={}
    for issue in sorted({target}|{p.parent.name for p in store.glob('*/frozen.json')}):
        keys=expected(issue)
        if not keys: continue
        path=store/issue/'frozen.json'
        def rows(state,reason=None):
            return {k:dict(state=state,**({'reason':reason} if reason else {})) for k in keys}
        if issue in conflicts:
            results[issue]=rows('failed','draw_source_conflict'); continue
        draw=draws.get(issue)
        if not draw:
            results[issue]=rows('waiting','draw_unconfirmed'); continue
        if not path.exists():
            results[issue]=rows('failed','meta_prediction_missing'); continue
        try:
            frozen=read(path); when=cycle.draw_time(draw)
            if int(frozen['issue'])!=int(issue) or when is None:
                raise ValueError('meta_identity_mismatch')
            for field in ('generated_at','frozen_at','input_cutoff'):
                stamp=datetime.fromisoformat(frozen[field])
                if stamp.tzinfo is None or stamp>=when:
                    raise ValueError('meta_not_provably_pre_draw')
            source_before_draw(root,path,when)
            if issue>=DUAL_FIRST:
                if frozen.get('schema_version')!=2: raise ValueError('meta_dual_prediction_missing')
                tracks={'meta-model':frozen['tracks']['model']['top6'],'meta-combined':frozen['tracks']['meta']['top6']}
                if frozen['top6']!=tracks['meta-combined']: raise ValueError('meta_alias_mismatch')
            else: tracks={'meta-legacy':frozen['top6']}
            if any(not isinstance(s,str) or len(s)!=6 or len(set(s)&set('鼠牛虎兔龙蛇马羊猴鸡狗猪'))!=6 for s in tracks.values()):
                raise ValueError('meta_invalid_six')
            actual=draw['special_zodiac']; dest=path.with_name('settled.json')
            if apply: rec=meta_run.settle(root,store,int(issue),confirmed_actual=actual)
            elif dest.exists(): rec=read(dest)
            else:
                results[issue]=rows('ready'); continue
            if rec['issue']!=int(issue) or rec['actual']!=actual: raise ValueError('meta_settlement_conflict')
            observed={'meta-legacy':rec['hit']} if issue<DUAL_FIRST else {'meta-model':rec['tracks']['model']['hit'],'meta-combined':rec['tracks']['meta']['hit']}
            if any(observed[k]!=int(actual in s) for k,s in tracks.items()): raise ValueError('meta_settlement_conflict')
            results[issue]={k:dict(state='settled',actual=actual,top6_hit=bool(observed[k])) for k in keys}
        except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError) as error:
            results[issue]=rows('failed',str(error).splitlines()[0] or 'meta_settlement_failed')
    if apply and store.exists():
        try:
            cycle.atomic(store/'index.json',meta_run.journal_index(store))
            cycle.atomic(store/'evaluation.json',meta_run.evaluation(store))
        except (OSError,ValueError,KeyError,TypeError) as error:
            for group in results.values():
                for row in group.values():
                    if row['state']=='settled': row.update(state='failed',reason='meta_index_publish_failed',detail=str(error))
    return results

def verify(root,issue,settled,read_live):
    verified=[]; errors={}
    raw='https://raw.githubusercontent.com/ntr361-bot/ntr-v7/main/meta_experiment/journal/'
    keys=set(expected(issue))&settled
    if not keys: return verified,errors
    try:
        store=Path(root)/'meta_experiment/journal'
        for name in ('frozen.json','settled.json'):
            if read_live(raw+issue+'/'+name)!=read(store/issue/name): raise ValueError('meta_archive_readback_mismatch')
        if issue>=DUAL_FIRST:
            local=read(store/'index.json'); remote=read_live(raw+'index.json')
            if next(r for r in local['rows'] if str(r['issue'])==issue)!=next(r for r in remote['rows'] if str(r['issue'])==issue): raise ValueError('meta_index_readback_mismatch')
        verified.extend(sorted(keys))
    except (OSError,ValueError,KeyError,TypeError,StopIteration) as error:
        errors.update({k:str(error) or 'meta_readback_failed' for k in keys})
    return verified,errors
