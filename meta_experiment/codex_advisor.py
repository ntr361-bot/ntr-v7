"""Optional real Codex CLI inference. No repository or settlement secrets in prompt."""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

def advise(issue, report, singles, combined):
    if os.environ.get('META_CODEX_ENABLED')!='true':
        return {'state':'disabled','reason':'Codex未启用'}
    key=os.environ.get('OPENAI_API_KEY')
    if not key or not shutil.which('codex'):
        return {'state':'unavailable','reason':'Codex凭据或CLI未配置，使用算法兜底'}
    # Only pre-draw model outputs, past statistics and candidate scores are passed.
    payload=dict(issue=issue, models=report['models'], pairwise=report['pairwise'],
                 model_candidates=singles, meta_candidates=combined,
                 lower_bounds=report['lower_bounds'],samples=report['candidate_samples'])
    prompt=('作为实验决策审查器，独立选择A组单模型正反向策略与B组多模型综合策略。'
            '仅可选择给定候选键，分别说明依据；历史表现不保证未来表现。'
            '不要调用网络或工具，不要访问任何文件；不要假定当期开奖结果。\n'+
            json.dumps(payload,ensure_ascii=False,sort_keys=True))
    digest=hashlib.sha256(prompt.encode()).hexdigest()
    schema={'type':'object','properties':{
        'model_strategy':{'type':'string','enum':list(singles)},
        'meta_strategy':{'type':'string','enum':list(combined)},
        'reason':{'type':'string'}},
        'required':['model_strategy','meta_strategy','reason'],'additionalProperties':False}
    try:
        with tempfile.TemporaryDirectory(prefix='meta-codex-') as d:
            root=Path(d)
            schema_file=root/'schema.json'
            output=root/'answer.json'
            schema_file.write_text(json.dumps(schema),encoding='utf-8')
            # Do not inherit GitHub tokens, ledger credentials, or user config.
            env={k:os.environ[k] for k in ('PATH','LANG','LC_ALL') if k in os.environ}
            env.update(HOME=d,CODEX_HOME=str(root/'codex-home'),OPENAI_API_KEY=key)
            login=subprocess.run(['codex','login','--with-api-key'],input=key,text=True,
                                 cwd=d,env=env,capture_output=True,timeout=20)
            if login.returncode: raise RuntimeError('login')
            del env['OPENAI_API_KEY']
            cmd=['codex','exec','--skip-git-repo-check','--sandbox','read-only',
                 '--output-schema',str(schema_file),'--output-last-message',str(output),'-']
            if os.environ.get('META_CODEX_MODEL'):
                cmd[2:2]=['--model',os.environ['META_CODEX_MODEL']]
            run=subprocess.run(cmd,input=prompt,text=True,cwd=d,env=env,
                               capture_output=True,timeout=120)
            if run.returncode: raise RuntimeError('exec')
            answer=json.loads(output.read_text(encoding='utf-8'))
            if (answer.get('model_strategy') not in singles or
                answer.get('meta_strategy') not in combined or
                not isinstance(answer.get('reason'),str) or not answer['reason'].strip()):
                raise ValueError('schema')
            return {'state':'used','provider':'codex-cli','input_sha256':digest,
                    'model_strategy':answer['model_strategy'],'meta_strategy':answer['meta_strategy'],
                    'reason':answer['reason'][:1500]}
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
        return {'state':'fallback','input_sha256':digest,'reason':'Codex调用失败、超时或结果无效；使用独立算法兜底'}
