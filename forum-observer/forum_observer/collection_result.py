"""Read the last verified collection receipt visible before a decision or draw."""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

from .core import SCORING_RULE_VERSION, verify_scored_result
from .publish_collection import verify_publication
from .schedule import COLLECTION_CUTOFF, TZ

FIRST_ISSUE = '2026334'


def latest(root, folder, cutoff, *, revision=None):
    root, folder = Path(root), Path(folder)
    if cutoff.tzinfo is None:
        raise ValueError('cutoff requires timezone')
    local_draw = cutoff.astimezone(TZ)
    hour, minute = COLLECTION_CUTOFF
    evidence_cutoff = local_draw.replace(hour=hour, minute=minute, second=0, microsecond=0)

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root)
    relative = folder.relative_to(root).as_posix()
    revision = revision or git('rev-list','--first-parent','-1','--before='+cutoff.isoformat(),'HEAD').decode().strip()
    if not revision:
        return None
    paths = git('ls-tree','-r','--name-only',revision,'--',relative+'/collection-runs').decode().splitlines()
    options = []
    for path in paths:
        receipt = json.loads(git('show',f'{revision}:{path}'))
        if (receipt.get('issue')!=folder.name or not receipt.get('draft_published')
                or receipt.get('report_published') is not True
                or type(receipt.get('valid_materials')) is not int or receipt['valid_materials'] <= 0
                or receipt.get('valid_authors') != receipt['valid_materials']):
            continue
        stamp = datetime.fromisoformat(receipt['fetched_at'])
        if (stamp.tzinfo and stamp < cutoff and stamp < evidence_cutoff
                and stamp.astimezone(TZ).date() == local_draw.date()):
            options.append((stamp,path,receipt))
    for _,path,r in sorted(options,reverse=True):
        def read_committed(file):
            return git('show', f'{revision}:{file.relative_to(root).as_posix()}')

        try:
            run_id = str(r['run_id'])
            attempt = r['run_attempt']
            if not run_id.isdecimal() or type(attempt) is not int or attempt < 1:
                continue
            if path != f'{relative}/collection-runs/{run_id}-{attempt}.json':
                continue
            verify_publication(folder, folder.name, run_id, attempt, read_committed)
            source = relative + '/rounds/' + r['round'] + '/draft-status.json'
            payload = git('show', f'{revision}:{source}')
        except (ValueError, KeyError, TypeError, subprocess.CalledProcessError):
            continue
        d = json.loads(payload)
        if (d.get('issue')!=folder.name or not d.get('pre_draw_verified') or
                d.get('fetched_at')!=r['fetched_at'] or d.get('scoring_rule_version')!=SCORING_RULE_VERSION
                or str(d.get('collection_run_id')) != run_id or d.get('collection_run_attempt') != attempt
                or d.get('valid_materials') != r['valid_materials']):
            continue
        try:
            verify_scored_result(d,min_materials=1,checked_at=datetime.fromisoformat(d['fetched_at']))
        except (ValueError,KeyError,TypeError):
            continue
        keys = ('issue','fetched_at','ranking','top1','top3','top6','valid_materials','scoring_rule_version','scoring_rules','material_counts')
        record = {k:d[k] for k in keys if k in d}
        record.update(classification='experimental_unverified_leaderboard', collection_status=d['status'],
                      quality_status='below_minimum_samples' if d['valid_materials']<25 else 'meets_minimum_samples',
                      minimum_valid_materials=25,decision_source='collection_receipt',source_commit=revision,
                      source_draft=source,source_sha256=r['draft_sha256'],frozen_at=d['fetched_at'])
        record['digest']=hashlib.sha256(json.dumps(record,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        return record
    return None
