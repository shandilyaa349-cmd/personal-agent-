"""Durable reviewed task objectives with real bounded local specialist operations."""
from __future__ import annotations
import hashlib,hmac,json,re,threading,time,uuid
import contextlib
from concurrent.futures import ThreadPoolExecutor
from .engine import safe_text
from . import objective_delivery as delivery
from . import workflow_bindings as binding
from .workspace_files import create_file,read_file
from .objective_reasoning import ROLES as MODEL_ROLES, MAX_QUESTION
from . import requirements_review as requirements
MAX_ATTEMPTS=2
TERMINAL={'completed','failed','cancelled','skipped'}
ISOLATED_ROLES={'software_development','testing','security'}
GATE_PREDICATES={'findings_present','findings_absent'} | requirements.PREDICATES

def _gate_observation(prior,predicate):
    if predicate in requirements.PREDICATES:
        return requirements.observe(prior,predicate)
    findings=prior.get('findings')
    if not isinstance(findings,list):raise ValueError('Invalid static findings receipt')
    return bool(findings)==(predicate=='findings_present'),{'observed_findings_count':len(findings)}
PARALLEL_READ_ROLES={'research','memory','software_development','testing','security','verification','resource_optimization','recovery'}
def _parallel_safe(role,args):
    return role in PARALLEL_READ_ROLES or (role=='reporting' and args.get('kind')=='checklist')
ROLES={
 'master_orchestrator':('coordinator','Exact reviewed dependency plan and durable state'),
 'model_analyst':('local','Owner-reviewed question; genuine local-model advisory rationale only'),
 'model_critic':('local','Owner-reviewed question; genuine local-model critique only'),
 'research':('local','Project lexical evidence or explicitly supplied owner-approved public HTTPS GET'),
 'browser':('standalone_only','Interactive browser permissions and takeover are not objective tools'),
 'computer_use':('standalone_only','Interactive owned computer fixture controls are not objective tools'),
 'software_development':('local','Static Python structure inspection; no code execution or edits'),
 'testing':('local','Python syntax validation; no execution of supplied code'),
 'security':('local','Static Python risky construct inspection; not a security guarantee'),
 'document':('local','Generated note, DOCX, PDF, XLSX, PPTX'),
 'memory':('local','Explicit project-scoped memory search'),
 'communication':('local','Local EML draft only; no send'),
 'automation':('local','Durable local reminder scheduling'),
 'verification':('local','Exact registered artifact integrity, prior stage receipt or owner-supplied prerequisite decision'),
 'resource_optimization':('local','Actual OS memory counters and bounded recommendation'),
 'recovery':('local','Revalidate prior generated note/artifact receipt without overwrite'),
 'reporting':('local','Checklist or generated report from actual dependency receipts'),
}
def validate_objective(steps,project_id=None):
    if project_id is not None and (not isinstance(project_id,str) or not re.fullmatch('[a-f0-9]{32}',project_id)):raise ValueError('Invalid project scope')
    if not isinstance(steps,list) or not 1<=len(steps)<=15:raise ValueError('Objective needs one to fifteen stages')
    result=[];ids=set()
    for item in steps:
        if not isinstance(item,dict) or not {'id','role','args','depends_on'}<=set(item) or set(item)-{'id','role','args','depends_on','when','execution_mode','bind'}:raise ValueError('Invalid typed stage')
        sid,role,args,deps=(item[k] for k in ('id','role','args','depends_on'))
        if not isinstance(sid,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,31}',sid) or sid in ids:raise ValueError('Invalid or duplicate stage ID')
        ids.add(sid)
        if not isinstance(deps,list) or len(deps)>14 or not all(isinstance(v,str) for v in deps) or len(set(deps))!=len(deps) or sid in deps:raise ValueError('Invalid dependencies')
        if not isinstance(role,str) or role not in ROLES or ROLES[role][0]!='local' or not isinstance(args,dict):raise ValueError('Unsupported specialist role')
        keys=set(args)
        def text(key,limit=2000):
            value=args.get(key)
            if not isinstance(value,str):raise ValueError('Invalid text argument')
            value=safe_text(value)
            if len(value)>limit:raise ValueError('Text argument too long')
            return value
        if role in ('research','memory') and keys=={'query'} and project_id:clean={'query':text('query',200)}
        elif role=='research' and keys=={'url','query'} and project_id:
            from .browser_navigation import _scope
            if not isinstance(args['url'],str) or len(args['url'])>280:raise ValueError('Invalid exact source URL')
            exact,_,_=_scope(args['url'])
            clean={'url':exact,'query':text('query',200)}
        elif role in MODEL_ROLES and keys=={'question'}:clean={'question':text('question',MAX_QUESTION)}
        elif role in ('software_development','testing','security') and keys=={'source'}:clean={'source':text('source')}
        elif role=='document' and keys=={'kind','text'} and args['kind']=='note':clean={'kind':'note','text':text('text')}
        elif role=='document' and keys=={'kind','title','body'} and args['kind'] in ('document','pdf','spreadsheet','presentation'):clean={'kind':args['kind'],'title':text('title',120),'body':text('body')}
        elif role=='communication' and keys=={'subject','body'}:clean={'subject':text('subject',120),'body':text('body')}
        elif role=='automation' and keys=={'seconds','text'} and type(args['seconds']) is int and 1<=args['seconds']<=999:clean={'seconds':args['seconds'],'text':text('text',1000)}
        elif role=='verification' and args.get('kind')=='requirements':
            if 'backend' in args:
                from .langchain_local import clean_review
                clean=clean_review(args)
            else:clean=requirements.clean(args)
        elif role=='verification' and keys=={'artifact_id'} and isinstance(args['artifact_id'],str) and re.fullmatch('[a-f0-9]{32}',args['artifact_id']):clean={'artifact_id':args['artifact_id']}
        elif role in ('verification','recovery') and keys=={'stage_id'} and isinstance(args['stage_id'],str) and args['stage_id'] in deps:clean={'stage_id':args['stage_id']}
        elif role=='resource_optimization' and not keys:clean={}
        elif role=='reporting' and keys=={'kind','items'} and args['kind']=='checklist' and isinstance(args['items'],list) and 1<=len(args['items'])<=20 and all(isinstance(v,str) for v in args['items']):
            items=[safe_text(v) for v in args['items']]
            if sum(map(len,items))>4000:raise ValueError('Checklist too long')
            clean={'kind':'checklist','items':items}
        elif role=='reporting' and keys=={'kind','title'} and args['kind']=='report' and deps:clean={'kind':'report','title':text('title',120)}
        else:raise ValueError('Invalid specialist arguments or missing project scope')
        step={'id':sid,'role':role,'args':clean,'depends_on':deps}
        mode=item.get('execution_mode')
        if mode not in (None,'in_process','isolated_process'):raise ValueError('Invalid specialist execution mode')
        if mode=='isolated_process':
            if role not in ISOLATED_ROLES and not (role=='reporting' and clean.get('kind')=='checklist'):raise ValueError('Unsupported isolated stage role')
            step['execution_mode']=mode
        gate=item.get('when')
        if gate is not None:
            if not isinstance(gate,dict) or set(gate)!={'stage_id','predicate'} or not isinstance(gate['stage_id'],str) or gate['stage_id'] not in deps or not isinstance(gate['predicate'],str) or gate['predicate'] not in GATE_PREDICATES:raise ValueError('Invalid conditional dependency')
            step['when']={'stage_id':gate['stage_id'],'predicate':gate['predicate']}
        if item.get('bind') is not None:
            step['bind']=binding.clean_binding(item['bind'],role,clean,deps)
        result.append(step)
    if any(dep not in ids for step in result for dep in step['depends_on']):raise ValueError('Unknown dependency')
    binding.validate_sources(result)
    by_id={step['id']:step for step in result}
    for step in result:
        if 'when' not in step:continue
        gate=step['when'];src=by_id[gate['stage_id']]
        if gate['predicate'] in requirements.PREDICATES:
            if src['role']!='verification' or src['args'].get('kind')!='requirements':
                raise ValueError('Prerequisite condition requires a reviewed prerequisite dependency')
            # Owner assertions must never become authorization to run tools,
            # send communications, perform research, or mutate other systems.
            if not (step['role']=='document' and step['args'].get('kind')=='note' or step['role']=='reporting'):
                raise ValueError('Prerequisite conditions can select local notes or reports only')
        elif src['role']!='security':
            raise ValueError('Condition requires a reviewed static security dependency')
    done=set()
    while len(done)<len(ids):
        more={s['id'] for s in result if set(s['depends_on'])<=done}
        if more<=done:raise ValueError('Dependency cycle')
        done|=more
    return result

_NATURAL_SEPARATOR = re.compile(r'(?i)(?:\.\s+then\s+|,\s*then\s+|,?\s+and then\s+)')
_QUOTED_NOTE_PREFIX = re.compile(r"""(?i)^(?:please\s+)?(?:create|write|make|prepare|build)\s+(?:a\s+)?(?:local\s+)?note\s+with\s+the\s+sentence\s+(["'])""")


def _natural_clauses(literal):
    """A quoted note is data, not a sequence of commands.

    Only the known note syntax opts into quoting. An unexpected suffix or
    unterminated quote fails closed rather than being consumed as note text.
    """
    clauses = []
    while literal:
        prefix = _QUOTED_NOTE_PREFIX.match(literal)
        if prefix:
            quote = prefix.group(1)
            close = None
            for pos in range(prefix.end(), len(literal)):
                if literal[pos] != quote:
                    continue
                # Apostrophes inside contractions do not close a single quote.
                if quote == "'" and pos + 1 < len(literal) and literal[pos-1].isalnum() and literal[pos+1].isalnum():
                    continue
                close = pos + 1
                break
            if close is None:
                raise ValueError('Unterminated quoted note')
            suffix = literal[close:]
            clauses.append(literal[:close])
            if suffix.strip() in ('', '.'):
                break
            separator = _NATURAL_SEPARATOR.match(suffix)
            if separator is None:
                raise ValueError('Unexpected text after quoted note')
            literal = suffix[separator.end():]
        else:
            separator = _NATURAL_SEPARATOR.search(literal)
            if separator is None:
                clauses.append(literal)
                break
            clauses.append(literal[:separator.start()])
            literal = literal[separator.end():]
        if not literal:
            raise ValueError('Missing explicit natural-language step')
    return clauses


def natural_commands(prompt):
    """Translate only explicit local note/checklist requests, preserving every listed item.

    This is a narrow deterministic grammar, never permission to infer external actions.
    An explicit count conflict fails closed rather than asking a small model to omit items.
    """
    literal=re.sub(r'(?i)^please\s+', '', prompt.strip(), count=1)
    # Explicit single-source evidence request only: no model-generated URLs,
    # search, login, navigation, upload, or send. The existing exact URL validator
    # and project/hash approval apply before the network worker can fetch.
    source_request=re.match(r'(?i)^(?:read|review)\s+(?:the\s+)?(?:public\s+)?(?:page|source)\s+(?:https?://)',literal)
    if source_request:
        source=re.fullmatch(r'(?is)(?:read|review)\s+(?:the\s+)?(?:public\s+)?(?:page|source)\s+(https://[^\s,]+),\s+(?:extract|explain|summarize)\s+([^,|;]+),\s*(?:and\s+)?then\s+(?:prepare|create|write|make|generate|produce)\s+(?:a\s+)?(?:cited\s+)?(?:word|docx)\s+report(?:\s+for\s+me)?\.?',literal)
        if source is None:
            raise ValueError('Specify one exact public HTTPS source, one evidence query, and one Word report')
        url,query=source.groups()
        if re.search(r'(?i)https?://|\b(?:and|then)\s+(?:send|upload|download|submit|delete|log\s+in)\b',query):
            raise ValueError('Public evidence query must not request additional actions')
        return ['research: '+url+' | '+query,'report: Reviewed public source report']
    if not re.match(r'(?i)^(?:create|write|make|prepare|build)\s+(?:a\s+)?(?:local\s+)?(?:checklist|note)\b',literal):return None
    # Do not reinterpret the older explicit note-about and checklist-colon grammar.
    if not re.match(r'(?i)^(?:create|write|make|prepare|build)\s+(?:a\s+)?(?:local\s+)?(?:checklist\s+with\s+|note\s+with\s+the\s+sentence\s+)',literal):return None
    clauses=_natural_clauses(literal)
    if len(clauses)>15:raise ValueError('Too many explicit steps')
    out=[]
    for n,clause in enumerate(clauses):
        clause=clause.strip()
        if n>0:clause=re.sub(r'(?i)^please\s+', '', clause,count=1)
        checklist=re.fullmatch(r'(?is)(?:create|write|make|prepare|build)\s+(?:a\s+)?(?:local\s+)?checklist\s+with\s+(?:(?:exactly\s+)?(one|two|three|four|five|six|seven|eight|nine|ten|[1-9]|1[0-9]|20)\s+items?\s*:\s*|items?\s*:\s*)(.+)',clause)
        if checklist:
            declared,raw=checklist.groups();raw=raw.strip().removesuffix('.')
            expected=None
            if declared:
                words='one two three four five six seven eight nine ten'.split();expected=words.index(declared.lower())+1 if declared.lower() in words else int(declared)
            if '|' in raw:items=[x.strip() for x in raw.split('|')]
            elif expected==1 and ',' not in raw:items=[raw]
            elif expected is not None and ',' in raw:
                # Commas define items. Keep conjunctions inside phrases when
                # the declared count already matches; a final Oxford-less
                # conjunction can explicitly supply the one missing item.
                items=[x.strip() for x in re.split(r',\s*(?:and\s+)?',raw,flags=re.I)]
                if len(items)==expected-1:
                    tail=re.split(r'\s+and\s+',items[-1],flags=re.I)
                    if len(tail)==2:items[-1:]=tail
            else:
                items=[x.strip() for x in re.split(r',\s*(?:and\s+)?|\s+and\s+',raw,flags=re.I)]
            if not 1<=len(items)<=20 or any(not x for x in items):raise ValueError('Supply one to twenty explicit checklist items')
            if expected is not None and expected!=len(items):raise ValueError('Declared checklist count does not match the supplied items')
            out.append('checklist: '+'|'.join(items));continue
        note=re.fullmatch(r'(?is)(?:create|write|make|prepare|build)\s+(?:a\s+)?(?:local\s+)?note\s+with\s+the\s+sentence\s+(.+)',clause)
        if note:
            value=note.group(1).strip()
            if len(value)>=2 and value[0]==value[-1] and value[0] in ('"',"'"):value=value[1:-1]
            out.append('note: '+value);continue
        if n>0 and re.fullmatch(r'(?i)(?:produce|make|create|write|generate|prepare)\s+(?:a\s+)?(?:summary\s+)?report\.?',clause):
            out.append('report: Reviewed objective report');continue
        raise ValueError('Unsupported explicit natural-language step; provide a reviewed workflow')
    return out

def parse_commands(commands,project_id=None,*,allow_public=False):
    if not isinstance(commands,list) or not 1<=len(commands)<=15:raise ValueError('Invalid command plan')
    steps=[]
    for i,raw in enumerate(commands):
        if not isinstance(raw,str):raise ValueError('Invalid command')
        raw=raw.strip()
        deps=[f'stage_{i}'] if i else []
        gate=None;mode=None;parallel=False
        if allow_public:
            conditional=re.match(r'(?is)^if (stage_[1-9][0-9]*) (findings|requirements) (present|absent|met|not_met|unknown):\s*(.+)$',raw)
            if conditional:
                ref,kind,which,raw=conditional.groups()
                predicate=kind.lower()+'_'+which.lower()
                if predicate not in GATE_PREDICATES:raise ValueError('Unsupported exact predicate')
                gate={'stage_id':ref,'predicate':predicate};deps=[ref]
            if raw.lower().startswith('parallel:'):
                if gate:raise ValueError('Parallel stage cannot override a conditional dependency')
                parallel=True;deps=[];raw=raw[9:].strip()
            if raw.lower().startswith('independent '):
                mode='isolated_process';raw=raw[12:].strip()
        raw=re.sub(r'(?i)^(?:create|make|write) (?:a )?checklist\s*:', 'checklist:',raw);raw=re.sub(r'(?i)^(?:create|write|make) (?:a )?note (?:about|on) ', 'note: ',raw)
        if raw.lower().startswith('note:'):role='document';args={'kind':'note','text':raw[5:].strip()}
        elif raw.lower().startswith('checklist:'):role='reporting';args={'kind':'checklist','items':[v.strip() for v in raw[10:].split('|')]}
        elif allow_public and re.match(r'(?i)^research:?\s+https://',raw):
            raw=re.sub(r'(?i)^research:?\s+','',raw)
            parts=raw.split('|',1);role='research';args={'url':parts[0].strip(),'query':parts[1].strip() if len(parts)==2 else 'Retrieve public source evidence'}
        elif allow_public and raw.lower().startswith('analyst:'):role='model_analyst';args={'question':raw[8:].strip()}
        elif allow_public and raw.lower().startswith('critic:'):role='model_critic';args={'question':raw[7:].strip()}
        elif allow_public and re.match(r'(?i)^review (?:requirements|prerequisites)(?: with langchain)?:',raw):
            role='verification';prefix,payload=raw.split(':',1);args=requirements.parse_command(payload)
            if prefix.lower().endswith(' with langchain'):args['backend']='langchain'
        elif allow_public and raw.lower().startswith('inspect code:'):role='software_development';args={'source':raw[13:].strip()}
        elif allow_public and raw.lower().startswith('check syntax:'):role='testing';args={'source':raw[13:].strip()}
        elif allow_public and raw.lower().startswith('security scan:'):role='security';args={'source':raw[14:].strip()}
        elif raw.lower().startswith('research:'):role='research';args={'query':raw[9:].strip()}
        elif raw.lower().startswith('memory:'):role='memory';args={'query':raw[7:].strip()}
        elif raw.lower().startswith('report:'):role='reporting';args={'kind':'report','title':raw[7:].strip()}
        elif re.fullmatch(r'(?i)(?:make|create|write|generate) (?:a )?report',raw):role='reporting';args={'kind':'report','title':'Reviewed objective report'}
        elif raw.lower().startswith('document:') and '\n' in raw:
            title,body=raw[9:].split('\n',1);role='document';args={'kind':'document','title':title.strip(),'body':body.strip()}
        elif raw.lower().startswith('email draft:') and '\n' in raw:
            subject,body=raw[12:].split('\n',1);role='communication';args={'subject':subject.strip(),'body':body.strip()}
        else:raise ValueError('Unsupported objective command')
        if parallel and not _parallel_safe(role,args):raise ValueError('Only read-only specialists can be planned in parallel')
        if not gate and not parallel and role=='reporting' and args.get('kind')=='report' and steps:
            # Join every prior stage so a report can summarize every receipt, not just its immediate predecessor.
            deps=[step['id'] for step in steps]
        step={'id':f'stage_{i+1}','role':role,'args':args,'depends_on':deps}
        if gate:step['when']=gate
        if mode:step['execution_mode']=mode
        steps.append(step)
    return validate_objective(steps,project_id)

class ObjectiveStore:
    def __init__(self,engine,app,policy=None):
        self.engine=engine;self.app=app;self.policy=policy;self.tick_lock=threading.Lock();self.model_choice=None;self.role_model_choice=None;self.model_receipt=None;self.model_daily_usage=None
        from .goal_insights import GoalInsights
        self.insights=GoalInsights(engine)
        from .isolated_worker import ObjectiveIsolatedWorker
        self.isolated_worker=ObjectiveIsolatedWorker(engine,policy)
        with engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS objective_runs(id TEXT PRIMARY KEY,title BLOB NOT NULL,project_id TEXT,prompt BLOB,source TEXT NOT NULL,plan_hash TEXT NOT NULL,state TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,idem TEXT UNIQUE,notify_terminal INTEGER NOT NULL DEFAULT 0)''')
            if not any(r["name"]=="notify_terminal" for r in c.execute("PRAGMA table_info(objective_runs)")):
                c.execute("ALTER TABLE objective_runs ADD COLUMN notify_terminal INTEGER NOT NULL DEFAULT 0")
            c.execute('''CREATE TABLE IF NOT EXISTS objective_steps(run_id TEXT NOT NULL,step_id TEXT NOT NULL,ordinal INTEGER NOT NULL,receipt_id TEXT UNIQUE NOT NULL,tool TEXT NOT NULL,args BLOB NOT NULL,deps BLOB NOT NULL,state TEXT NOT NULL,attempts INTEGER NOT NULL,next_try REAL NOT NULL,lease_until REAL,lease_token TEXT,result BLOB,started_at REAL,finished_at REAL,PRIMARY KEY(run_id,step_id))''')
            columns={r['name'] for r in c.execute('PRAGMA table_info(objective_steps)')}
            if 'branch_gate' not in columns:c.execute('ALTER TABLE objective_steps ADD COLUMN branch_gate BLOB')
            if 'execution_mode' not in columns:c.execute("ALTER TABLE objective_steps ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'in_process'")
            delivery.initialize(c)
            binding.initialize(c)
    def _row(self,c,rid):
        row=c.execute('SELECT * FROM objective_runs WHERE id=?',(rid,)).fetchone()
        if not row:raise KeyError(rid)
        return row
    def _view(self,c,row):
        d={k:row[k] for k in ('id','project_id','source','plan_hash','state','created_at','updated_at')};d['status']=d['state'];d['notify_terminal']=bool(row['notify_terminal']);d['title']=self.engine.dec(row['title']);d['prompt']=self.engine.dec(row['prompt']) if row['prompt'] else None;d['steps']=[]
        for step in c.execute('SELECT * FROM objective_steps WHERE run_id=? ORDER BY ordinal',(row['id'],)):
            d['steps'].append({'id':step['step_id'],'role':step['tool'],'args':json.loads(self.engine.dec(step['args'])),'depends_on':json.loads(self.engine.dec(step['deps'])),'state':step['state'],'attempts':step['attempts'],'started_at':step['started_at'],'finished_at':step['finished_at'],'result':json.loads(self.engine.dec(step['result'])) if step['result'] else None})
            if step['branch_gate']:d['steps'][-1]['when']=json.loads(self.engine.dec(step['branch_gate']))
            if step['execution_mode']=='isolated_process':d['steps'][-1]['execution_mode']='isolated_process'
            if step['output_binding']:
                d['steps'][-1]['bind']=binding.decode(self.engine,step['output_binding'])
                if step['state'] in binding.WAITING:
                    try:
                        binding.ready(self,c,row['id'],step)
                        approved=binding.approved_args(self,c,row['id'],step)
                        d['steps'][-1]['binding_status']='approved' if approved else 'awaiting_review'
                    except (ValueError,RuntimeError,KeyError):
                        d['steps'][-1]['binding_status']='waiting_for_dependency'
        d['conversation_delivery']=delivery.view(row)
        d['progress']={'completed':sum(s['state']=='completed' for s in d['steps']),'total':len(d['steps']),'failed':sum(s['state']=='failed' for s in d['steps'])}
        skipped=sum(s['state']=='skipped' for s in d['steps'])
        if skipped:d['progress']['skipped']=skipped
        return d
    def create(self,title,steps,project_id=None,prompt=None,source='typed',idem=None,notify_terminal=False,delivery_session=None):
        title=safe_text(title)
        if len(title)>120:raise ValueError('Plan title too long')
        steps=validate_objective(steps,project_id)
        if idem is not None and not re.fullmatch('[A-Za-z0-9_-]{1,100}',idem):raise ValueError('Invalid idempotency key')
        payload=[title,project_id,prompt,source,steps]
        if notify_terminal:payload.append({'notify_terminal':True})
        if delivery_session is not None:payload.append({'delivery_session':delivery_session})
        digest=hmac.new(self.engine.key_material,json.dumps(payload,sort_keys=True,ensure_ascii=False).encode(),hashlib.sha256).hexdigest()
        with self.engine.tx() as c:
            if project_id is not None and not c.execute('SELECT 1 FROM projects WHERE id=?',(project_id,)).fetchone():raise KeyError(project_id)
            if idem is not None:
                old=c.execute('SELECT * FROM objective_runs WHERE idem=?',(idem,)).fetchone()
                if old:
                    if old['plan_hash']!=digest:raise ValueError('Idempotency conflict')
                    return self._view(c,old)
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if delivery_session is not None and not delivery.target_valid(c,delivery_session,project_id):raise ValueError('Delivery conversation must be active and in the exact objective project')
            if c.execute('SELECT COUNT(*) FROM objective_runs').fetchone()[0]>=100:raise RuntimeError('Execution run limit reached')
            rid=uuid.uuid4().hex;now=time.time()
            c.execute('INSERT INTO objective_runs(id,title,project_id,prompt,source,plan_hash,state,created_at,updated_at,idem,notify_terminal,delivery_session,delivery_epoch,delivery_state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,self.engine.enc(title),project_id,self.engine.enc(prompt) if prompt else None,source,digest,'awaiting_approval',now,now,idem,int(notify_terminal),delivery_session,delivery.epoch(c) if delivery_session is not None else None,'pending' if delivery_session is not None else 'off'))
            for i,s in enumerate(steps):
                c.execute('INSERT INTO objective_steps(run_id,step_id,ordinal,receipt_id,tool,args,deps,state,attempts,next_try,lease_until,lease_token,result,started_at,finished_at,branch_gate,execution_mode,output_binding) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,s['id'],i,uuid.uuid4().hex,s['role'],self.engine.enc(json.dumps(s['args'])),self.engine.enc(json.dumps(s['depends_on'])),'waiting',0,now,None,None,None,None,None,self.engine.enc(json.dumps(s['when'])) if 'when' in s else None,s.get('execution_mode','in_process'),self.engine.enc(json.dumps(s['bind'])) if 'bind' in s else None))
            return self._view(c,self._row(c,rid))
    def list(self):
        with self.engine.tx() as c:return {'objectives':[self._view(c,row) for row in c.execute('SELECT * FROM objective_runs ORDER BY rowid DESC')]}
    def get(self,rid):
        with self.engine.tx() as c:return self._view(c,self._row(c,rid))
    def metrics(self):
        with self.engine.tx() as c:
            return {'run_states':{r['state']:r['n'] for r in c.execute('SELECT state,COUNT(*) n FROM objective_runs GROUP BY state')},'step_states':{r['state']:r['n'] for r in c.execute('SELECT state,COUNT(*) n FROM objective_steps GROUP BY state')},'total_attempts':c.execute('SELECT COALESCE(SUM(attempts),0) FROM objective_steps').fetchone()[0]}
    def approve(self,rid,digest):
        with self.engine.tx() as c:
            row=self._row(c,rid)
            if not hmac.compare_digest(row['plan_hash'],digest):raise ValueError('Approval does not match exact plan')
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if row['state']=='awaiting_approval':
                if row['delivery_session'] and (row['delivery_epoch']!=delivery.epoch(c) or not delivery.target_valid(c,row['delivery_session'],row['project_id'])):raise ValueError('Exact delivery permission changed; create a fresh objective')
                c.execute("UPDATE objective_runs SET state='approved',updated_at=? WHERE id=?",(time.time(),rid))
            elif row['state']=='cancelled':raise RuntimeError('Execution cancelled')
            return self._view(c,self._row(c,rid))
    def binding_review(self,rid,sid):
        with self.engine.tx() as c:
            self._row(c,rid)
            step=c.execute("SELECT * FROM objective_steps WHERE run_id=? AND step_id=?",(rid,sid)).fetchone()
            if not step:raise KeyError(sid)
            return binding.review_data(self,c,rid,step)
    def binding_approve(self,rid,sid,review_hash):
        with self.engine.tx() as c:
            self._row(c,rid)
            step=c.execute("SELECT * FROM objective_steps WHERE run_id=? AND step_id=?",(rid,sid)).fetchone()
            if not step:raise KeyError(sid)
            binding.approve(self,c,rid,step,review_hash)
            return self._view(c,self._row(c,rid))
    def _cancel(self,c,rid):
        c.execute("UPDATE objective_runs SET state='cancelled',updated_at=? WHERE id=? AND state NOT IN ('completed','failed','cancelled')",(time.time(),rid))
        c.execute("UPDATE objective_runs SET delivery_state='cancelled' WHERE id=? AND delivery_state='pending' AND state='cancelled'",(rid,))
        c.execute("UPDATE objective_steps SET state='cancelled',lease_token=NULL,lease_until=NULL,finished_at=? WHERE run_id=? AND state NOT IN ('completed','failed','cancelled','skipped')",(time.time(),rid))
    def cancel(self,rid):
        with self.engine.tx() as c:self._row(c,rid);self._cancel(c,rid);view=self._view(c,self._row(c,rid))
        self.isolated_worker.cancel(rid)
        return view
    def pause(self,rid):
        with self.engine.tx() as c:
            row=self._row(c,rid)
            if row['state'] not in ('approved','running'):raise RuntimeError('Only approved or running execution can be paused')
            # The executor holds engine.lock through each local effect and receipt.
            # A claim not yet executed can be invalidated; retain its attempt count.
            c.execute("UPDATE objective_steps SET state='retry',lease_until=NULL,lease_token=NULL,next_try=? WHERE run_id=? AND state='running'",(time.time(),rid))
            c.execute("UPDATE objective_runs SET state='paused',updated_at=? WHERE id=?",(time.time(),rid))
            view=self._view(c,self._row(c,rid))
        self.isolated_worker.cancel(rid)
        return view
    def resume(self,rid):
        with self.engine.tx() as c:
            row=self._row(c,rid)
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if row['state']!='paused':raise RuntimeError('Only paused execution can resume')
            c.execute("UPDATE objective_runs SET state='approved',updated_at=? WHERE id=?",(time.time(),rid))
            return self._view(c,self._row(c,rid))
    def stop(self):
        with self.engine.tx() as c:
            for row in c.execute("SELECT id FROM objective_runs WHERE state NOT IN ('completed','failed','cancelled')").fetchall():self._cancel(c,row['id'])
        self.isolated_worker.cancel()
    def _refresh(self,c,rid):
        states=[r['state'] for r in c.execute('SELECT state FROM objective_steps WHERE run_id=?',(rid,))]
        if states and all(s in ('completed','skipped') for s in states):state='completed'
        elif any(s=='failed' for s in states):
            state='failed';c.execute("UPDATE objective_steps SET state='cancelled',lease_until=NULL,lease_token=NULL,finished_at=? WHERE run_id=? AND state IN ('waiting','retry','running')",(time.time(),rid))
        else:state='running'
        changed=c.execute("UPDATE objective_runs SET state=?,updated_at=? WHERE id=? AND state IN ('approved','running')",(state,time.time(),rid)).rowcount
        if changed and state in ('completed','failed') and self._row(c,rid)['notify_terminal']:
            text='Local objective completed. Review verified receipts.' if state=='completed' else 'Local objective stopped after a failed stage. Review the recorded results.'
            self.insights._suggest(c,'objective',rid,'terminal:'+state,text)
        if changed and state in ('completed','failed'):delivery.deliver(self.engine,c,self._row(c,rid))
    def _claim(self,parallel_only=False):
        with self.engine.tx() as c:
            if self.engine._stopped(c):return None
            now=time.time()
            for run in c.execute("SELECT id FROM objective_runs WHERE state IN ('approved','running') ORDER BY rowid").fetchall():
                rid=run['id'];rows=c.execute('SELECT * FROM objective_steps WHERE run_id=? ORDER BY ordinal',(rid,)).fetchall();states={r['step_id']:r['state'] for r in rows}
                for r in rows:
                    if r['state']=='running' and r['lease_until']>now:continue
                    if r['state'] not in ('waiting','retry','running') or r['next_try']>now:continue
                    deps=json.loads(self.engine.dec(r['deps']))
                    if not all(states[d] in ('completed','skipped') for d in deps):continue
                    args=json.loads(self.engine.dec(r['args']))
                    gate=json.loads(self.engine.dec(r['branch_gate'])) if r['branch_gate'] else None
                    skipped=[d for d in deps if states[d]=='skipped']
                    skip_result=None
                    if skipped and (gate or r['tool']!='reporting' or args.get('kind')!='report'):
                        skip_result={'skipped':True,'reason':'dependency_not_executed','dependencies':skipped,'executed':False}
                    elif gate:
                        prior=self._dependency(c,rid,r['step_id'],gate['stage_id'])
                        try:matches,observed=_gate_observation(prior,gate['predicate'])
                        except ValueError:
                            c.execute("UPDATE objective_steps SET state='failed',result=?,finished_at=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=?",(self.engine.enc(json.dumps({'error':'Conditional dependency has no eligible receipt'})),now,rid,r['step_id']))
                            self._refresh(c,rid);break
                        if not matches:skip_result={'skipped':True,'reason':'predicate_false','when':gate,**observed,'executed':False}
                    if skip_result is not None:
                        c.execute("UPDATE objective_steps SET state='skipped',result=?,finished_at=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=?",(self.engine.enc(json.dumps(skip_result)),now,rid,r['step_id']))
                        states[r['step_id']]='skipped';self._refresh(c,rid);continue
                    if r['output_binding']:
                        try:approved=binding.approved_args(self,c,rid,r)
                        except (ValueError,RuntimeError,KeyError):
                            c.execute("UPDATE objective_steps SET state='failed',result=?,finished_at=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=?",(self.engine.enc(json.dumps({'error':'Output dependency could not be bound safely'})),now,rid,r['step_id']))
                            self._refresh(c,rid);break
                        if approved is None:continue
                        args=approved[0]
                    if r['execution_mode']=='isolated_process':
                        if self.policy is not None and self.policy.snapshot().get('isolated_worker_allowed') is not True:continue
                        args['_execution_mode']='isolated_process'
                    if parallel_only and not _parallel_safe(r['tool'],args):continue
                    if r['attempts']>=MAX_ATTEMPTS:
                        c.execute("UPDATE objective_steps SET state='failed',lease_until=NULL,lease_token=NULL,result=?,finished_at=? WHERE run_id=? AND step_id=?",(self.engine.enc(json.dumps({'error':'Retry budget exhausted; no completion claimed'})),time.time(),rid,r['step_id']));self._refresh(c,rid);break
                    token=uuid.uuid4().hex
                    c.execute("UPDATE objective_steps SET state='running',attempts=attempts+1,lease_until=?,lease_token=?,started_at=COALESCE(started_at,?) WHERE run_id=? AND step_id=?",(now+(60 if r['tool'] in MODEL_ROLES else 30),token,now,rid,r['step_id']))
                    c.execute("UPDATE objective_runs SET state='running',updated_at=? WHERE id=?",(now,rid))
                    return rid,r['step_id'],token,r['receipt_id'],r['tool'],args
            return None
    def _artifact(self,receipt,kind,title,body):
        from .artifacts import create_artifact
        info=create_artifact(self.engine.root,receipt,kind,title,body)
        with self.engine.tx() as c:self.engine._store_artifact(c,receipt,info['path'],info['name'],info['mime_type'])
        return self._verify_artifact(receipt)
    def _verify_artifact(self,artifact_id):
        data,name,mime=self.engine.artifact_download(artifact_id)
        return {'artifact_id':artifact_id,'name':name,'mime_type':mime,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'note':'Registered local artifact integrity verified; claims not fact checked'}
    def _verify_scoped_artifact(self,artifact_id,pid,*,require_index):
        from .attachment_sources import _owners
        # Hold the same engine lock across scope validation and actual byte read.
        # The owner-only download endpoint remains separate from this objective.
        with self.engine.lock:
            with self.engine.tx() as c:
                row=c.execute("SELECT task_id FROM artifacts WHERE id=?",(artifact_id,)).fetchone()
                if not row:raise KeyError(artifact_id)
                owners=_owners(c,"artifact:"+artifact_id,row["task_id"],artifact_id)
                if owners!=({pid} if pid else set()):
                    raise ValueError("Artifact outside reviewed objective project scope")
                if pid and require_index and not c.execute("SELECT 1 FROM project_documents WHERE project_id=? AND kind='artifact' AND reference=?",(pid,artifact_id)).fetchone():
                    raise ValueError("Artifact not linked to this project")
            return self._verify_artifact(artifact_id)
    def _dependency(self,c,rid,sid,dep):
        current=c.execute('SELECT deps FROM objective_steps WHERE run_id=? AND step_id=?',(rid,sid)).fetchone()
        if dep not in json.loads(self.engine.dec(current['deps'])):raise ValueError('Not an approved direct dependency')
        row=c.execute("SELECT result FROM objective_steps WHERE run_id=? AND step_id=? AND state='completed'",(rid,dep)).fetchone()
        if not row or not row['result']:raise RuntimeError('Dependency receipt unavailable')
        return json.loads(self.engine.dec(row['result']))
    def _compute(self,rid,sid,role,args,receipt):
        with self.engine.tx() as c:
            row=self._row(c,rid);pid=row['project_id']
            if pid and not c.execute('SELECT 1 FROM projects WHERE id=?',(pid,)).fetchone():raise KeyError(pid)
        if role=='document':
            if args['kind']=='note':
                text=args['text'];data=text.encode();relative=receipt+'.txt';digest=hashlib.sha256(data).hexdigest()
                try:create_file(self.engine.workspace,relative,text)
                except FileExistsError:pass
                read_file(self.engine.workspace,relative,len(data),digest)
                return {'path':'notes/'+relative,'bytes':len(data),'sha256':digest,'note':'Exact local note verified'}
            return self._artifact(receipt,args['kind'],args['title'],args['body'])
        if role=='communication':
            result=self._artifact(receipt,'email_draft',args['subject'],args['body']);result['sent']=False;return result
        if role=='automation':
            task=self.engine.submit(f"remind me in {args['seconds']} seconds: {args['text']}",'objective-'+receipt)
            return {'task_id':task['id'],'status':task['status'],'due_at':task['due_at'],'note':'Local reminder registered; delivery not claimed'}
        if role=='research':
            result=self.app.state.project_retrieval.retrieve(pid,args['query'],'lexical',5,False)
            return {'scope':'project_only','project_id':pid,'matches':result.get('matches',[]),'untrusted_content':True,'note':'Indexed evidence only; no live web research or fact verification'}
        if role=='memory':
            from .project_store import ProjectStore
            result=ProjectStore(self.engine).memory(pid,args['query'])
            return {'scope':'project_only','project_id':pid,'memory':result['memory'][:10],'matched_count':len(result['memory'])}
        if role in ('software_development','testing','security'):
            from .isolated_worker_child import static_result
            return static_result(role,args['source'])
        if role=='resource_optimization':
            from .resource_report import system_memory
            counters=system_memory();available=counters['available_bytes']
            if available is None:return {'passed':False,'note':'OS memory counters unavailable'}
            return {'memory':counters,'recommendation':'Keep one local model and bounded workers' if available<2*1024**3 else 'Measure memory before increasing concurrency','note':'Observed counters; no resource setting changed'}
        if role in ('verification','recovery'):
            if role=='verification' and args.get('kind')=='requirements':
                if args.get('backend')=='langchain':
                    from .langchain_local import execute
                    return execute(args)
                return requirements.evaluate(args)
            if 'artifact_id' in args:
                artifact_id=args['artifact_id']
                return self._verify_scoped_artifact(artifact_id,pid,require_index=True)
            with self.engine.tx() as c:prior=self._dependency(c,rid,sid,args['stage_id'])
            if 'artifact_id' in prior:
                result=self._verify_scoped_artifact(prior['artifact_id'],pid,require_index=False)
                if result['sha256']!=prior['sha256']:raise RuntimeError('Receipt changed')
            elif 'path' in prior and re.fullmatch(r'notes/[a-f0-9]{32}\.txt',prior['path']):
                read_file(self.engine.workspace,prior['path'][6:],prior['bytes'],prior['sha256']);result={k:prior[k] for k in ('path','bytes','sha256')}
            else:raise ValueError('Dependency has no recoverable file receipt')
            result['source_stage']=args['stage_id'];result['note']='Existing receipt reverified; no overwrite or restoration claimed';return result
        if role=='reporting':
            if args['kind']=='checklist':return {'checklist':[{'number':n,'item':v,'done':False} for n,v in enumerate(args['items'],1)],'note':'Checklist built; items not executed'}
            with self.engine.tx() as c:
                deps=json.loads(self.engine.dec(c.execute('SELECT deps FROM objective_steps WHERE run_id=? AND step_id=?',(rid,sid)).fetchone()['deps']))
                lines=[]
                for dep in deps:
                    state=c.execute('SELECT state FROM objective_steps WHERE run_id=? AND step_id=?',(rid,dep)).fetchone()['state']
                    if state=='skipped':
                        lines.append('Stage '+dep+': skipped; reviewed dependency/condition did not permit execution')
                        continue
                    prior=self._dependency(c,rid,sid,dep)
                    facts=[]
                    for key in ('artifact_id','path','bytes','sha256','status','due_at','matched_count','passed','sent','source_stage','source_url','raw_body_sha256','excerpt_sha256'):
                        value=prior.get(key)
                        if isinstance(value,(str,int,bool)):facts.append(key+'='+str(value)[:180])
                    for key in ('checklist','matches','memory','findings','functions','classes'):
                        if isinstance(prior.get(key),list):facts.append(key+'_count='+str(len(prior[key])))
                    lines.append('Stage '+dep+': completed; '+('; '.join(facts) or 'receipt recorded')+'; '+str(prior.get('note','Recorded result'))[:200])
                    if isinstance(prior.get('checklist'),list):
                        for item in prior['checklist'][:20]:
                            if isinstance(item,dict) and isinstance(item.get('item'),str):
                                lines.append('  Checklist item (not executed): '+item['item'])
                    if prior.get('status')=='reviewed_requirements':
                        lines.append('  Prerequisite decision (owner-supplied, not independently verified): '+prior['decision']+' ('+prior['mode']+')')
                        if prior.get('adapter',{}).get('backend')=='langchain':
                            lines.append('  Local LangChain Core tool: '+prior['adapter']['tool']+' (version '+prior['adapter']['version']+'; no model or remote tracing)')
                        for item in prior['checks']:
                            lines.append('  Requirement: '+item['name']+' = '+item['state']+(' | Owner evidence: '+item['evidence'] if 'evidence' in item else ''))
                    if prior.get('status')=='local_model_draft' and isinstance(prior.get('draft'),str):
                        lines.append('  Advisory model draft (not fact verified or executed): '+prior['draft'][:1600])
                    if prior.get('source_url') and prior.get('evidence'):
                        lines.append('Public source literal evidence (untrusted text): '+str(prior['evidence'])[:240])
            return self._artifact(receipt,'document',args['title'],'\n'.join(lines))
        raise ValueError('Unsupported role')
    def _public_source(self,rid,sid,token,args):
        from . import research
        from .project_research_reports import _evidence
        def stopped():
            with self.engine.tx() as c:
                row=c.execute("SELECT state,lease_token,lease_until FROM objective_steps WHERE run_id=? AND step_id=?",(rid,sid)).fetchone()
                return self.engine._stopped(c) or not row or row["state"]!="running" or row["lease_token"]!=token or row["lease_until"]<=time.time() or self._row(c,rid)["state"] not in ("approved","running")
        if stopped():raise RuntimeError("Public source lease revoked")
        result=research._research_single(args["url"],time.monotonic()+research.TIMEOUT_SECONDS,should_stop=stopped)
        if stopped():raise RuntimeError("Public source lease revoked")
        text=result.get("excerpt")
        raw=result.get("raw_body_sha256")
        if result.get("url")!=args["url"] or result.get("status")!="fetched" or not isinstance(text,str) or len(text)>4000 or not isinstance(raw,str) or not re.fullmatch("[0-9a-f]{64}",raw):
            raise RuntimeError("Unverified public source")
        quote=_evidence(text,args["query"])
        literal=quote["text"] if quote else ""
        literal="".join(ch for ch in literal if ch in "\n\t" or (ord(ch)>=32 and not 127<=ord(ch)<=159 and not 0xd800<=ord(ch)<=0xdfff and ord(ch) not in (0xfffe,0xffff)))[:240]
        return {"status":"fetched","source_url":args["url"],"title":str(result.get("title",""))[:300],
                "raw_body_sha256":raw,"excerpt_sha256":hashlib.sha256(text.encode()).hexdigest(),
                "evidence":literal,"untrusted_content":True,"network_used":True,"note":"Exact approved public HTTPS GET; source evidence not independent fact verification"}

    def _perform_model(self,rid,sid,token,role,args):
        # No engine lock across inference: STOP/pause/cancel must invalidate the lease immediately.
        from .objective_reasoning import draft, ReasoningCancelled
        def active():
            with self.engine.tx() as c:
                step=c.execute("SELECT state,lease_token,lease_until FROM objective_steps WHERE run_id=? AND step_id=?",(rid,sid)).fetchone()
                return bool(step and step["state"]=="running" and step["lease_token"]==token
                    and step["lease_until"]>time.time() and self._row(c,rid)["state"] in ("approved","running")
                    and not self.engine._stopped(c))
        if not active():return
        model_token=None;reservation=None;usage={};outcome="failed"
        try:
            choice=self.role_model_choice(role) if self.role_model_choice is not None else self.model_choice() if self.model_choice is not None else None
            if not choice or self.policy is None:
                result={"status":"model_unavailable","error":"Configure one supported local model before executing this reviewed stage"}
                state="failed"
            else:
                provider,model,_=choice
                try:model_token=self.policy.try_model()
                except ResourceDeferred:
                    if self.model_daily_usage is not None:self.model_daily_usage.pressure_deferred(role)
                    raise
                if not active():return
                from .model_budget import budget_scope,usage_scope,effective_budget
                with budget_scope(self.policy.model_limits(),cancelled=lambda:not active()),usage_scope() as usage:
                    if self.model_daily_usage is not None:
                        reservation=self.model_daily_usage.reserve(role,effective_budget(provider,streaming=True).tokens)
                    result=draft(role,args["question"],provider,model,active,self.policy.context_budget())
                    result["usage"]=dict(usage)
                    outcome="completed"
                if self.model_receipt is not None:self.model_receipt(role,provider,model,result["usage"])
                state="completed"
        except ResourceDeferred as error:
            # Admission pressure is not a failed inference and does not consume attempts.
            # Daily allowance deferrals back off; a confirmed cap change is rechecked.
            retry_after=getattr(error,"retry_after_seconds",3)
            with self.engine.tx() as c:
                c.execute("UPDATE objective_steps SET state='retry',attempts=attempts-1,next_try=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=? AND state='running' AND lease_token=?",(time.time()+retry_after,rid,sid,token))
            return
        except ReasoningCancelled:
            outcome="cancelled"
            return
        except Exception:
            result={"status":"model_failed","error":"Local specialist produced no accepted advisory draft"}
            state="failed"
        finally:
            try:
                if reservation is not None:self.model_daily_usage.finish(reservation,outcome,usage)
            finally:
                if model_token is not None:self.policy.release(model_token)
        # The exact lease must still be live after model output. Never publish late output.
        with self.engine.tx() as c:
            step=c.execute("SELECT state,lease_token,lease_until FROM objective_steps WHERE run_id=? AND step_id=?",(rid,sid)).fetchone()
            if not step or step["state"]!="running" or step["lease_token"]!=token or step["lease_until"]<=time.time() or self._row(c,rid)["state"] not in ("approved","running"):return
            if self.engine._stopped(c):self._cancel(c,rid);return
            c.execute("UPDATE objective_steps SET state=?,result=?,finished_at=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=? AND lease_token=?",(state,self.engine.enc(json.dumps(result)),time.time(),rid,sid,token))
            self._refresh(c,rid)

    def _perform(self,rid,sid,token,receipt,tool,args):
        if tool in MODEL_ROLES:return self._perform_model(rid,sid,token,tool,args)
        # Read-only/static work may overlap. Writable stages stay serialized against STOP.
        lock=contextlib.nullcontext() if _parallel_safe(tool,args) else self.engine.lock
        with lock:
            with self.engine.tx() as c:
                step=c.execute('SELECT * FROM objective_steps WHERE run_id=? AND step_id=?',(rid,sid)).fetchone()
                if not step or step['state']!='running' or step['lease_token']!=token or self._row(c,rid)['state'] not in ('approved','running'):return
                if self.engine._stopped(c):self._cancel(c,rid);return
                gate=json.loads(self.engine.dec(step['branch_gate'])) if step['branch_gate'] else None
                decision=None
                binding_stamp=None
                if step['output_binding']:
                    try:approved=binding.approved_args(self,c,rid,step)
                    except (ValueError,RuntimeError,KeyError):approved=None
                    if approved is None or approved[0]!=args:
                        c.execute("UPDATE objective_steps SET state='waiting',attempts=MAX(0,attempts-1),lease_until=NULL,lease_token=NULL,binding_review=NULL WHERE run_id=? AND step_id=?",(rid,sid))
                        return
                    binding_stamp=approved[1]
                if gate:
                    prior=self._dependency(c,rid,sid,gate['stage_id'])
                    try:matches,observed=_gate_observation(prior,gate['predicate'])
                    except ValueError:matches=False;observed={}
                    if not matches:
                        c.execute("UPDATE objective_steps SET state='failed',result=?,finished_at=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=?",(self.engine.enc(json.dumps({'error':'Conditional receipt no longer eligible'})),time.time(),rid,sid))
                        self._refresh(c,rid);return
                    decision={'when':gate,**observed,'predicate_matched':True}
            from .isolated_worker import IsolationDeferred
            try:
                if args.get('_execution_mode')=='isolated_process':
                    payload={k:v for k,v in args.items() if k!='_execution_mode'}
                    result=self.isolated_worker.compute(receipt,rid,token,'checklist_builder' if tool=='reporting' else tool,payload)
                else:result=self._public_source(rid,sid,token,args) if tool=='research' and 'url' in args else self._compute(rid,sid,tool,args,receipt)
                state='failed' if result.get('passed') is False else 'completed'
            except IsolationDeferred:
                with self.engine.tx() as c:
                    c.execute("UPDATE objective_steps SET state='retry',attempts=attempts-1,next_try=?,lease_token=NULL,lease_until=NULL WHERE run_id=? AND step_id=? AND state='running' AND lease_token=?",(time.time()+1,rid,sid,token))
                return
            except Exception:result={'error':'Local tool did not produce a verified result'};state='failed'
            if decision is not None:result['condition_receipt']=decision
            if binding_stamp is not None:result['binding_receipt']=binding_stamp
            with self.engine.tx() as c:
                step=c.execute('SELECT * FROM objective_steps WHERE run_id=? AND step_id=?',(rid,sid)).fetchone()
                if not step or step['state']!='running' or step['lease_token']!=token or self._row(c,rid)['state'] not in ('approved','running'):return
                if self.engine._stopped(c):self._cancel(c,rid);return
                if state=='failed' and tool in ('research','memory','verification','resource_optimization','recovery') and step['attempts']<MAX_ATTEMPTS:state='retry'
                c.execute('UPDATE objective_steps SET state=?,next_try=?,lease_until=NULL,lease_token=NULL,result=?,finished_at=? WHERE run_id=? AND step_id=?',(state,time.time()+1,self.engine.enc(json.dumps(result)),time.time() if state in TERMINAL else None,rid,sid))
                self._refresh(c,rid)
    def tick(self):
        if not self.tick_lock.acquire(blocking=False):return
        tokens=[]
        try:
            delivery.poll(self.engine)
            first=self.policy.try_worker() if self.policy is not None else "legacy"
            if first is None:return
            tokens.append(first)
            claim=self._claim()
            if claim is None:return
            if claim[4] in MODEL_ROLES:
                # Use only the shared model slot, avoiding a worker->model deadlock in low-RAM mode.
                if self.policy is not None:self.policy.release(tokens.pop())
                self._perform(*claim);return
            second=None
            if _parallel_safe(claim[4],claim[5]):
                slot=self.policy.try_worker() if self.policy is not None else "legacy"
                if slot is not None:
                    tokens.append(slot);second=self._claim(parallel_only=True)
                    if second is None:
                        tokens.pop()
                        if self.policy is not None:self.policy.release(slot)
            if second is None:self._perform(*claim)
            else:
                with ThreadPoolExecutor(max_workers=2,thread_name_prefix='objective-read') as pool:
                    jobs=[pool.submit(self._perform,*item) for item in (claim,second)]
                    for job in jobs:job.result()
        finally:
            if self.policy is not None:
                for token in tokens:self.policy.release(token)
            self.tick_lock.release()

from fastapi import Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
import httpx
from .resource_policy import ResourceDeferred
class ObjectiveStep(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str=Field(min_length=1,max_length=32)
    role:str=Field(min_length=1,max_length=40)
    args:dict
    depends_on:list[str]=Field(default_factory=list,max_length=14)
    when:dict|None=None
    execution_mode:str|None=None
    bind:dict|None=None
class ObjectiveInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(default='Local objective',min_length=1,max_length=120)
    prompt:str|None=Field(default=None,max_length=1500)
    project_id:str|None=Field(default=None,max_length=32)
    steps:list[ObjectiveStep]|None=Field(default=None,min_length=1,max_length=15)
    idempotency_key:str|None=Field(default=None,max_length=100)
    notify_terminal:bool=False
    inputs:dict|None=None
    delivery_session:str|None=Field(default=None,pattern='^[a-f0-9]{32}$')
class StageBindingApproval(BaseModel):
    model_config=ConfigDict(extra='forbid')
    review_hash:str=Field(pattern='^[a-f0-9]{64}$')
class ObjectiveApproval(BaseModel):
    model_config=ConfigDict(extra='forbid')
    plan_hash:str=Field(pattern='^[a-f0-9]{64}$')

def install_objectives(app,store,auth,call,choose_model):
    store.model_choice=choose_model;store.role_model_choice=choose_model
    guard=[Depends(auth)]
    @app.get('/api/objectives/roles',dependencies=guard)
    def roles():return {'roles':[{'id':k,'status':v[0],'description':v[1]} for k,v in ROLES.items()]}
    @app.get('/api/objectives/langchain-status',dependencies=guard)
    def langchain_status():
        from .langchain_local import unavailable_reason, VERSION, TRACE_VERSION
        reason=unavailable_reason()
        return {'available':reason is None,'reason':reason,'required_langchain_core':VERSION,'required_langsmith':TRACE_VERSION,'scope':'reviewed_local_requirements_only','remote_tracing_permitted':False}

    def prepare(req):
        prompt=call(safe_text,req.prompt) if req.prompt is not None else None
        if req.steps is not None:
            return call(binding.expand,[s.model_dump(exclude_none=True) for s in req.steps],req.inputs),prompt,'typed'
        if req.inputs is not None:raise HTTPException(400,'Named inputs require explicit typed steps')
        if prompt is None:raise HTTPException(400,'Provide prompt or reviewed steps')
        if store.engine.stopped():raise HTTPException(409,'Emergency stop active')
        explicit=prompt.lower().startswith('workflow:')
        try:
            translated=None if explicit else natural_commands(prompt)
        except ValueError as error:
            raise HTTPException(400,str(error)) from None
        commands=translated if translated is not None else ([v.strip() for v in prompt[9:].split(';')] if explicit else re.split(r'(?i),\s*then\s+|\s+and then\s+',prompt))
        if translated is not None and any(re.match(r'(?i)^research:\s+https://',item) for item in translated) and not req.project_id:
            raise HTTPException(400,'Select a project for exact public source research before approval')
        try:return parse_commands(commands,req.project_id,allow_public=True),prompt,'deterministic'
        except ValueError:
            if explicit or translated is not None or len(commands)>1:raise HTTPException(400,'Unsupported explicit objective commands')
        try:
            choice=choose_model("planning")
            if not choice:raise HTTPException(503,'Use explicit local commands or configure local model')
            provider,model,draft=choice
            answer=draft('Return JSON array of safe local commands: note: TEXT; checklist: ITEM|ITEM; research: QUERY; memory: QUERY; report: TITLE. No external actions. Example ["note: Draft","checklist: Review|Finish"]. Request: '+prompt,model,planning=True)
            return parse_commands(json.loads(answer),req.project_id),prompt,provider
        except ResourceDeferred as error:raise HTTPException(503,str(error))
        except (ValueError,RuntimeError,httpx.HTTPError):raise HTTPException(422,'Local model did not return a valid objective plan')
    @app.post('/api/objectives/plan',dependencies=guard)
    def plan(req:ObjectiveInput):
        steps,prompt,source=prepare(req);return {'steps':call(validate_objective,steps,req.project_id),'source':source,'executed':False}
    @app.get('/api/objectives',dependencies=guard)
    def listing():return call(store.list)
    @app.post('/api/objectives',dependencies=guard)
    def create(req:ObjectiveInput):
        steps,prompt,source=prepare(req);return call(store.create,req.title,steps,req.project_id,prompt,source,req.idempotency_key,req.notify_terminal,req.delivery_session)
    @app.get('/api/objectives/{rid}',dependencies=guard)
    def get(rid:str):return call(store.get,rid)
    @app.post('/api/objectives/{rid}/approve',dependencies=guard)
    def approve(rid:str,req:ObjectiveApproval):return call(store.approve,rid,req.plan_hash)
    @app.post('/api/objectives/{rid}/steps/{sid}/review',dependencies=guard)
    def review_binding(rid:str,sid:str):return call(store.binding_review,rid,sid)
    @app.post('/api/objectives/{rid}/steps/{sid}/approve',dependencies=guard)
    def approve_binding(rid:str,sid:str,req:StageBindingApproval):return call(store.binding_approve,rid,sid,req.review_hash)
    @app.post('/api/objectives/{rid}/pause',dependencies=guard)
    def pause(rid:str):return call(store.pause,rid)
    @app.post('/api/objectives/{rid}/resume',dependencies=guard)
    def resume(rid:str):return call(store.resume,rid)
    @app.post('/api/objectives/{rid}/cancel',dependencies=guard)
    def cancel(rid:str):return call(store.cancel,rid)
