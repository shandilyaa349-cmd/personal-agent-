"""Durable local goal insights and owner-approved event suggestions; no external actions."""
from __future__ import annotations
import datetime as dt
import hashlib,hmac,json,time,uuid
from .engine import safe_text,now,UTC

EVENT_KINDS={'reminder','task_completed','task_failed','goal_run','goal_cancelled','daily_briefing','public_research_change'}
class GoalInsights:
    def __init__(self,engine):
        self.engine=engine
        from .research_watch import ResearchWatches
        self.research_watches=ResearchWatches(engine)
        with engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS goal_milestones(id TEXT PRIMARY KEY,goal_id TEXT NOT NULL,title BLOB NOT NULL,target_completed INTEGER NOT NULL,deadline_utc TEXT,next_action BLOB NOT NULL,achieved_at TEXT,achieved_run_id TEXT,created_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS event_watches(id TEXT PRIMARY KEY,title BLOB NOT NULL,event_kind TEXT NOT NULL,suggestion BLOB NOT NULL,throttle_seconds INTEGER NOT NULL,approval_hash TEXT NOT NULL,state TEXT NOT NULL,cursor INTEGER NOT NULL,last_suggested REAL,created_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS local_suggestions(id TEXT PRIMARY KEY,source_kind TEXT NOT NULL,source_id TEXT NOT NULL,event_id TEXT NOT NULL,text BLOB NOT NULL,created_at TEXT NOT NULL,dismissed INTEGER NOT NULL,UNIQUE(source_kind,source_id,event_id))''')
        from .proactive_notifications import LocalNotifications
        self.notifications=LocalNotifications(engine)
    def _goal(self,c,gid):
        g=c.execute('SELECT * FROM goals WHERE id=?',(gid,)).fetchone()
        if not g:raise KeyError(gid)
        return g
    def _counts(self,c,gid):
        return {r['status']:r['n'] for r in c.execute('SELECT t.status,COUNT(*) n FROM goal_runs r JOIN tasks t ON r.run_id=t.id WHERE r.goal_id=? GROUP BY t.status',(gid,))}
    def _milestone(self,row,completed):
        d=dict(row);d['title']=self.engine.dec(d['title']);d['next_action']=self.engine.dec(d['next_action']);d['completed_runs']=completed;d['progress_percent']=min(100,round(100*completed/d['target_completed']))
        d['status']='achieved' if d['achieved_at'] else 'overdue' if d['deadline_utc'] and d['deadline_utc']<now() else 'in_progress'
        return d
    def metrics(self,gid):
        with self.engine.tx() as c:
            g=self._goal(c,gid);counts=self._counts(c,gid);completed=counts.get('completed',0)
            steps={r['status']:r['n'] for r in c.execute('SELECT t.status,COUNT(*) n FROM goal_runs r JOIN workflow_steps s ON s.parent_id=r.run_id JOIN tasks t ON t.id=s.child_id WHERE r.goal_id=? GROUP BY t.status',(gid,))}
            return {'goal_id':gid,'enabled':bool(g['enabled']),'next_due':g['next_due'],'last_run':g['last_run'],'run_states':counts,'step_states':steps,'completed_runs':completed,'milestones':[self._milestone(r,completed) for r in c.execute('SELECT * FROM goal_milestones WHERE goal_id=? ORDER BY rowid',(gid,))]}
    def add_milestone(self,gid,title,target,deadline,next_action):
        title=safe_text(title);next_action=safe_text(next_action) if next_action.strip() else ''
        if len(title)>120 or len(next_action)>400 or not 1<=target<=31:raise ValueError('Milestone bounds exceeded')
        if deadline:
            try:
                when=dt.datetime.fromisoformat(deadline.replace('Z','+00:00'))
                if when.utcoffset()!=dt.timedelta(0):raise ValueError
                deadline=when.astimezone(UTC).isoformat(timespec='seconds')
            except (ValueError,OverflowError):raise ValueError('Deadline must be ISO UTC timestamp') from None
        with self.engine.tx() as c:
            g=self._goal(c,gid)
            if not g['daily_at_utc'] and target>1:raise ValueError('One-off goals have at most one completed run')
            if c.execute('SELECT COUNT(*) FROM goal_milestones WHERE goal_id=?',(gid,)).fetchone()[0]>=20:raise RuntimeError('Milestone limit reached')
            mid=uuid.uuid4().hex;c.execute('INSERT INTO goal_milestones VALUES(?,?,?,?,?,?,NULL,NULL,?)',(mid,gid,self.engine.enc(title),target,deadline,self.engine.enc(next_action),now()))
            return self._milestone(c.execute('SELECT * FROM goal_milestones WHERE id=?',(mid,)).fetchone(),self._counts(c,gid).get('completed',0))
    def delete_milestone(self,gid,mid):
        with self.engine.tx() as c:
            self._goal(c,gid)
            if not c.execute('DELETE FROM goal_milestones WHERE goal_id=? AND id=?',(gid,mid)).rowcount:raise KeyError(mid)
            return {'deleted':True}
    def _cursor(self,c):return c.execute('SELECT COALESCE(MAX(rowid),0) FROM events').fetchone()[0]
    def _watch(self,row):
        d=dict(row);d.pop('cursor',None);d['title']=self.engine.dec(d['title']);d['suggestion']=self.engine.dec(d['suggestion']);return d
    def _find_watch(self,c,wid):
        row=c.execute('SELECT * FROM event_watches WHERE id=?',(wid,)).fetchone()
        if not row:raise KeyError(wid)
        return row
    def create_watch(self,title,kind,suggestion,throttle):
        title=safe_text(title);suggestion=safe_text(suggestion)
        if len(title)>120 or len(suggestion)>400 or kind not in EVENT_KINDS or not 60<=throttle<=86400:raise ValueError('Invalid local event watch or throttle')
        digest=hmac.new(self.engine.key_material,json.dumps([title,kind,suggestion,throttle],ensure_ascii=False).encode(),hashlib.sha256).hexdigest()
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            old=c.execute("SELECT * FROM event_watches WHERE approval_hash=? AND state!='disabled'",(digest,)).fetchone()
            if old:return self._watch(old)
            if c.execute('SELECT COUNT(*) FROM event_watches').fetchone()[0]>=30:raise RuntimeError('Event watch limit reached')
            wid=uuid.uuid4().hex;c.execute('INSERT INTO event_watches VALUES(?,?,?,?,?,?,?,?,NULL,?)',(wid,self.engine.enc(title),kind,self.engine.enc(suggestion),throttle,digest,'awaiting_approval',self._cursor(c),now()))
            return self._watch(self._find_watch(c,wid))
    def watches(self):
        with self.engine.tx() as c:return {'watches':[self._watch(r) for r in c.execute('SELECT * FROM event_watches ORDER BY rowid DESC')]}
    def approve(self,wid,digest):
        with self.engine.tx() as c:
            row=self._find_watch(c,wid)
            if not hmac.compare_digest(row['approval_hash'],digest):raise ValueError('Approval does not match watch')
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if row['state']!='awaiting_approval':raise RuntimeError('Watch is not awaiting approval')
            c.execute("UPDATE event_watches SET state='active',cursor=? WHERE id=?",(self._cursor(c),wid));return self._watch(self._find_watch(c,wid))
    def set_state(self,wid,action):
        with self.engine.tx() as c:
            row=self._find_watch(c,wid);state=row['state']
            if action=='pause' and state=='active':target='paused'
            elif action=='resume' and state=='paused':
                if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
                target='active'
            elif action=='disable' and state!='disabled':target='disabled'
            else:raise RuntimeError('Watch transition not allowed')
            c.execute('UPDATE event_watches SET state=?,cursor=? WHERE id=?',(target,self._cursor(c),wid));return self._watch(self._find_watch(c,wid))
    def stop(self):
        with self.engine.tx() as c:
            c.execute("UPDATE event_watches SET state='paused',cursor=? WHERE state='active'",(self._cursor(c),))
            c.execute("UPDATE event_watches SET state='disabled',cursor=? WHERE state='awaiting_approval'",(self._cursor(c),))
        self.research_watches.stop()
        self.notifications.stop()
    def suggestions(self):
        with self.engine.tx() as c:
            result=[]
            for row in c.execute('SELECT * FROM local_suggestions ORDER BY rowid DESC LIMIT 200'):
                d=dict(row);d['text']=self.engine.dec(d['text']);d['dismissed']=bool(d['dismissed']);result.append(d)
            return {'suggestions':result}
    def dismiss(self,sid):
        with self.engine.tx() as c:
            if not c.execute('UPDATE local_suggestions SET dismissed=1 WHERE id=?',(sid,)).rowcount:raise KeyError(sid)
            return {'dismissed':True}
    def _suggest(self,c,kind,source,event,text):
        # At most 500 retained suggestions; trim oldest dismissed entries only.
        n=c.execute('SELECT COUNT(*) FROM local_suggestions').fetchone()[0]
        if n>=500:
            c.execute('DELETE FROM local_suggestions WHERE id IN (SELECT id FROM local_suggestions WHERE dismissed=1 ORDER BY rowid LIMIT 50)')
            if c.execute('SELECT COUNT(*) FROM local_suggestions').fetchone()[0]>=500:return False
        return bool(c.execute('INSERT OR IGNORE INTO local_suggestions VALUES(?,?,?,?,?,?,0)',(uuid.uuid4().hex,kind,source,event,self.engine.enc(text),now())).rowcount)
    def tick(self):
        with self.engine.tx() as c:
            if self.engine._stopped(c):return
            for m in c.execute('SELECT * FROM goal_milestones WHERE achieved_at IS NULL').fetchall():
                rows=c.execute("SELECT r.run_id FROM goal_runs r JOIN tasks t ON t.id=r.run_id WHERE r.goal_id=? AND t.status='completed' ORDER BY r.scheduled_at,r.rowid",(m['goal_id'],)).fetchall()
                if len(rows)>=m['target_completed']:
                    evidence=rows[m['target_completed']-1]['run_id']
                    c.execute('UPDATE goal_milestones SET achieved_at=?,achieved_run_id=? WHERE id=?',(now(),evidence,m['id']))
                    text='Milestone reached: '+self.engine.dec(m['title'])
                    action=self.engine.dec(m['next_action'])
                    if action:text+='; suggested next action: '+action
                    self._suggest(c,'milestone',m['id'],evidence,text)
            for w in c.execute("SELECT * FROM event_watches WHERE state='active' ORDER BY rowid").fetchall():
                last=w['last_suggested'];cursor=w['cursor']
                rows=c.execute('SELECT rowid,id FROM events WHERE rowid>? AND kind=? ORDER BY rowid LIMIT 100',(cursor,w['event_kind'])).fetchall()
                for event in rows:
                    cursor=event['rowid'];current=time.time()
                    if last is not None and current-last<w['throttle_seconds']:continue
                    if self._suggest(c,'watch',w['id'],event['id'],self.engine.dec(w['suggestion'])):last=current
                c.execute('UPDATE event_watches SET cursor=?,last_suggested=? WHERE id=?',(cursor,last,w['id']))
        # Exact source monitoring has its own transactional claims and does not
        # hold the database lock across network requests.
        self.notifications.tick()
        self.research_watches.tick()
from fastapi import Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
class MilestoneInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=120)
    target_completed:int=Field(ge=1,le=31)
    deadline_utc:str|None=Field(default=None,max_length=40)
    next_action:str=Field(default='',max_length=400)
class WatchInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=120)
    event_kind:str=Field(max_length=40)
    suggestion:str=Field(min_length=1,max_length=400)
    throttle_seconds:int=Field(default=300,ge=60,le=86400)
class WatchApproval(BaseModel):
    model_config=ConfigDict(extra='forbid')
    approval_hash:str=Field(pattern='^[a-f0-9]{64}$')

def install_insights(app,store,auth,call):
    from .research_watch import install_research_watches
    install_research_watches(app,store.research_watches,auth,call)
    from .proactive_notifications import install_notifications
    install_notifications(app,store.notifications,auth,call)
    guard=[Depends(auth)]
    @app.get('/api/goal-insights/{gid}',dependencies=guard)
    def metrics(gid:str):return call(store.metrics,gid)
    @app.post('/api/goal-insights/{gid}/milestones',dependencies=guard)
    def milestone(gid:str,req:MilestoneInput):return call(store.add_milestone,gid,req.title,req.target_completed,req.deadline_utc,req.next_action)
    @app.delete('/api/goal-insights/{gid}/milestones/{mid}',dependencies=guard)
    def delete(gid:str,mid:str,confirm:bool=False):
        if not confirm:raise HTTPException(409,'Explicit deletion confirmation required')
        return call(store.delete_milestone,gid,mid)
    @app.get('/api/event-watches',dependencies=guard)
    def watches():return call(store.watches)
    @app.post('/api/event-watches',dependencies=guard)
    def create(req:WatchInput):return call(store.create_watch,req.title,req.event_kind,req.suggestion,req.throttle_seconds)
    @app.post('/api/event-watches/{wid}/approve',dependencies=guard)
    def approve(wid:str,req:WatchApproval):return call(store.approve,wid,req.approval_hash)
    @app.post('/api/event-watches/{wid}/pause',dependencies=guard)
    def pause(wid:str):return call(store.set_state,wid,'pause')
    @app.post('/api/event-watches/{wid}/resume',dependencies=guard)
    def resume(wid:str):return call(store.set_state,wid,'resume')
    @app.post('/api/event-watches/{wid}/disable',dependencies=guard)
    def disable(wid:str):return call(store.set_state,wid,'disable')
    @app.get('/api/local-suggestions',dependencies=guard)
    def suggestions():return call(store.suggestions)
    @app.post('/api/local-suggestions/{sid}/dismiss',dependencies=guard)
    def dismiss(sid:str):return call(store.dismiss,sid)
