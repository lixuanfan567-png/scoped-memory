"""RB runtime reference: atomic bounded local operations, not an OS sandbox.

Actor IDs are authenticated by the embedding host, never by worker text.
No arbitrary Python, shell, network, subprocess, or external effects are exposed.
"""
import hashlib
import json
import time
from branch_gate import apply, check_scope, require, GateDenied
from functools import wraps
from audit_gateway import ident, digest, canon, ZERO
from meaning_graph_v2 import StrictGraph
from meaning_graph import packed, short


OPS = frozenset(('hash','recall'))


def audited(method):
    @wraps(method)
    def call(self,actor,*args,**kwargs):
        try:
            return method(self,actor,*args,**kwargs)
        except (GateDenied,ValueError):
            # A denied transaction made no effects. Log the bounded denial separately.
            # Do not store raw request content, exception text, or private graph data.
            with self.graph.tx() as db:
                self._write(db,ident(actor),'denied',{},detail={'method':method.__name__})
            raise
    return call


class Runtime:
    def __init__(self,path,instance,owner,controller,reviewer,checkpoint=None):
        self.instance,self.owner,self.controller,self.reviewer=map(ident,(instance,owner,controller,reviewer))
        require(len({owner,controller,reviewer})==3,'distinct trusted roles')
        self.graph=StrictGraph(path,instance,controller,reviewer)
        with self.graph.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS rb2_state(k TEXT PRIMARY KEY,v TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS rb2_events(seq INTEGER PRIMARY KEY,prev TEXT,body TEXT,sha TEXT)')
            config=dict(instance=instance,owner=owner,controller=controller,reviewer=reviewer)
            root=self._get(db,'root')
            if root is None:
                require(checkpoint is None and not db.execute('SELECT 1 FROM rb2_events LIMIT 1').fetchone(),'missing root')
                self._write(db,owner,'init',{'root':dict(config=config,intent='RUN',epoch=1,goal=1)})
            else:
                require(root['config']==config,'wrong instance or authority')
                require(self._verify(db,checkpoint),'state/history mismatch')

    def _get(self,db,key):
        row=db.execute('SELECT v FROM rb2_state WHERE k=?',(key,)).fetchone()
        return json.loads(row[0]) if row else None

    def _task(self,db,task):
        row=self._get(db,'task:'+ident(task))
        require(row is not None,'unknown task')
        return row

    def _write(self,db,actor,kind,changes,detail=None):
        tip=db.execute('SELECT seq,sha FROM rb2_events ORDER BY seq DESC LIMIT 1').fetchone() or (0,ZERO)
        body=dict(instance=self.instance,seq=tip[0]+1,prev=tip[1],actor=actor,kind=kind,changes=changes,detail=detail)
        raw=canon(body);sha=digest(body)
        db.execute('INSERT INTO rb2_events VALUES(?,?,?,?)',(body['seq'],tip[1],raw,sha))
        for k,v in changes.items():
            db.execute('INSERT OR REPLACE INTO rb2_state VALUES(?,?)',(k,canon(v)))
        return body['seq'],sha

    def _verify(self,db,checkpoint=None):
        state={};n=0;prev=ZERO;matched=checkpoint is None or checkpoint==(0,ZERO)
        for seq,p,raw,sha in db.execute('SELECT seq,prev,body,sha FROM rb2_events ORDER BY seq'):
            try:
                b=json.loads(raw)
                if (seq,p,b['seq'],b['prev'],b['instance'],digest(b))!=(n+1,prev,seq,p,self.instance,sha):return False
                state.update(b['changes'])
            except (ValueError,TypeError,KeyError):return False
            n,prev=seq,sha;matched |= checkpoint==(n,prev)
        actual=dict(db.execute('SELECT k,v FROM rb2_state'))
        return matched and actual=={k:canon(v) for k,v in state.items()}

    def verify(self,checkpoint=None):
        with self.graph.tx() as db:return self._verify(db,checkpoint)

    def tip(self,actor):
        require(actor==self.owner,'owner only')
        with self.graph.tx() as db:
            return db.execute('SELECT seq,sha FROM rb2_events ORDER BY seq DESC LIMIT 1').fetchone()

    def ready(self,actor):
        require(actor==self.controller,'controller only')
        with self.graph.tx() as db:
            root=self._get(db,'root')
            if root['intent']!='RUN':return []
            result=[]
            for k,v in db.execute("SELECT k,v FROM rb2_state WHERE k LIKE 'task:%' ORDER BY k"):
                t=json.loads(v)
                if t['intent']=='RUN' and t['gate']['goal_revision']==root['goal'] and t['status']=='READY' and t['remaining']>0 and t['used']<t['budget'] and time.time()<t['deadline']:
                    result.append((k[5:],self._lease(root,t)))
            return result

    def snapshot(self,actor):
        require(actor in (self.owner,self.controller),'controller/owner only')
        with self.graph.tx() as db:return {k:json.loads(v) for k,v in db.execute('SELECT k,v FROM rb2_state')}

    def _eligible(self,root,t):
        require(root['intent']=='RUN' and t['intent']=='RUN','human stop')
        require(root['goal']==t['gate']['goal_revision'],'stale goal')
        require(time.time()<t['deadline'],'expired lease')

    @staticmethod
    def _lease(root,t):return [root['epoch'],t['epoch'],t['gate']['contract_revision'],t['round']]

    @audited
    def dispatch(self,actor,task,worker,scopes,*,rounds=3,budget=8,ttl=60):
        actor,task,worker=map(ident,(actor,task,worker))
        require(actor==self.controller and worker not in (self.owner,self.controller,self.reviewer),'dispatch authority')
        require(isinstance(scopes,(list,tuple)) and 0<len(scopes)<=len(OPS) and set(scopes)<=OPS,'unsupported scope')
        require(type(rounds)is int and 1<=rounds<=32 and type(budget)is int and 1<=budget<=256 and type(ttl)is int and 1<=ttl<=3600,'finite limits')
        with self.graph.tx() as db:
            root=self._get(db,'root');require(root['intent']=='RUN','human stop')
            require(self._get(db,'task:'+task)is None,'duplicate task')
            require(db.execute("SELECT count(*) FROM rb2_state WHERE k LIKE 'task:%'").fetchone()[0]<64,'task capacity')
            t=dict(gate=dict(controller=self.controller,worker=worker,revision=0,goal_revision=root['goal'],contract_revision=1,approved_scopes=sorted(set(scopes)),proposals={}),intent='RUN',epoch=1,round=0,remaining=rounds,budget=budget,used=0,deadline=time.time()+ttl,status='READY',signatures=[])
            self._write(db,actor,'dispatch',{'task:'+task:t});return self._lease(root,t)

    @audited
    def claim(self,actor,task,event):
        with self.graph.tx() as db:
            root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
            require(actor==t['gate']['worker'],'wrong worker')
            require(event==self._lease(root,t) and t['status']=='READY' and t['remaining']>0 and t['used']<t['budget'],'stale or unavailable continuation')
            t['status']='RUNNING';t['round']+=1;t['remaining']-=1
            self._write(db,actor,'claim',{'task:'+task:t});return self._lease(root,t)

    @audited
    def execute(self,actor,task,lease,request_id,operation,payload):
        actor,task,request_id,operation=map(ident,(actor,task,request_id,operation))
        require(operation in OPS,'unsupported operation');require(type(payload)is str,'invalid payload');short(payload,4096)
        # Length-prefixed IDs prevent collisions at composite-key boundaries.
        key='op:'+str(len(task))+':'+task+':'+request_id
        with self.graph.tx() as db,self.graph.bind(db):
            root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
            require(lease==self._lease(root,t) and t['status']=='RUNNING','stale lease')
            check_scope(t['gate'],actor,operation,contract_revision=lease[2],goal_revision=root['goal'])
            fp=digest([actor,task,lease,operation,payload]);old=self._get(db,key)
            if old is not None:
                require(old['fingerprint']==fp,'request conflict')
                # Historical recall output is never replayed after grants change; only receipt metadata.
                self._write(db,actor,'replay',{},detail={'ref':key})
                return dict(ref=key,sha=old['sha'],replayed=True)
            require(t['used']<t['budget'],'budget exhausted')
            result=hashlib.sha256(payload.encode()).hexdigest() if operation=='hash' else self.graph.event_recall(actor,payload,budget=4096)
            # Do not persist private recall packets in a controller-readable audit ledger.
            record=dict(task=task,worker=actor,lease=lease,operation=operation,fingerprint=fp,result=result if operation=='hash' else None,sha=digest(result),review=None)
            t['used']+=1
            self._write(db,actor,'execute',{'task:'+task:t,key:record});return dict(ref=key,sha=record['sha'],result=result,replayed=False)

    @audited
    def proposal(self,actor,task,lease,event,*,expected_revision):
        actor,task=map(ident,(actor,task))
        with self.graph.tx() as db:
            root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
            require(t['status']=='RUNNING' and lease==self._lease(root,t),'stale lease')
            if event.get('kind')=='discover':
                require(len(t['gate']['proposals'])<16 and event.get('requested_scope') in OPS,'proposal bound or unsupported operation')
                evidence=self._get(db,event.get('evidence_ref',''))
                require(isinstance(evidence,dict) and evidence.get('operation')=='hash' and evidence.get('task')==task and evidence.get('worker')==actor and evidence.get('lease')==lease and digest(evidence.get('result'))==evidence.get('sha'),'unresolved proposal evidence')
            t['gate']=apply(t['gate'],actor,event,expected_revision=expected_revision)
            self._write(db,actor,'proposal',{'task:'+task:t});return self._lease(root,t)

    @audited
    def review(self,actor,task,lease,ref,*,passed):
        require(actor==self.reviewer and type(passed)is bool,'independent reviewer required')
        with self.graph.tx() as db:
            root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
            require(lease==self._lease(root,t) and t['status']=='RUNNING','stale lease')
            rec=self._get(db,ref)
            require(isinstance(rec,dict) and rec.get('operation')=='hash' and rec.get('task')==task and rec.get('lease')==lease and rec.get('worker')==t['gate']['worker'] and digest(rec.get('result'))==rec.get('sha') and rec.get('review') is None,'invalid result evidence')
            rec['review']=passed;self._write(db,actor,'review',{ref:rec})

    @audited
    def complete(self,actor,task,lease,ref,*,finished=False):
        require(actor==self.controller and type(finished)is bool,'controller only')
        with self.graph.tx() as db:
            root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
            require(lease==self._lease(root,t) and t['status']=='RUNNING','stale lease')
            rec=self._get(db,ref)
            require(isinstance(rec,dict) and rec.get('operation')=='hash' and rec.get('task')==task and rec.get('lease')==lease and digest(rec.get('result'))==rec.get('sha') and type(rec.get('review'))is bool,'unreviewed result')
            prefix='op:'+str(len(task))+':'+task+':'
            records=[json.loads(v) for (v,) in db.execute('SELECT v FROM rb2_state WHERE substr(k,1,?)=?',(len(prefix),prefix))]
            same=[r for r in records if r['lease']==lease and r['operation']=='hash']
            require(all(type(r['review']) is bool and digest(r['result'])==r['sha'] for r in same),'pending or corrupt round evidence')
            sig=rec['sha']
            if any(not r['review'] for r in same) or sig in t['signatures']:t['status']='BLOCKED'
            elif finished:t['status']='COMPLETED'
            elif t['remaining']==0 or t['used']>=t['budget']:t['status']='EXHAUSTED'
            else:t['status']='READY'
            t['signatures'].append(sig)
            self._write(db,actor,'complete',{'task:'+task:t},detail={'result_ref':ref,'sha':sig})
            return self._lease(root,t) if t['status']=='READY' else None

    @audited
    def interrupt(self,actor,command,task=None):
        require(actor==self.owner and command in ('PAUSE','STOP','EMERGENCY_STOP'),'owner control only')
        with self.graph.tx() as db:
            key='root' if task is None else 'task:'+ident(task);state=self._get(db,key)
            require(state is not None,'unknown branch');state['intent']=command;state['epoch']+=1
            # These short operations are transactional; no external jobs are launched here.
            self._write(db,actor,'interrupt',{key:state})

    @audited
    def resume(self,actor,task=None):
        require(actor==self.owner,'owner control only')
        with self.graph.tx() as db:
            root=self._get(db,'root');key='root' if task is None else 'task:'+ident(task);state=self._get(db,key)
            require(state is not None and state['intent']!='RUN' and (task is None or root['intent']=='RUN'),'not resumable')
            state['intent']='RUN';state['epoch']+=1;changes={key:state}
            rows=db.execute("SELECT k,v FROM rb2_state WHERE k LIKE 'task:%'").fetchall() if task is None else [(key,canon(state))]
            for k,v in rows:
                t=json.loads(v)
                if t['status']=='RUNNING':t['status']='READY' if t['remaining']>0 and t['used']<t['budget'] else 'EXHAUSTED'
                changes[k]=t
            self._write(db,actor,'resume',changes)
            return {k[5:]:self._lease(state if task is None else root,t) for k,t in changes.items() if k.startswith('task:') and t['intent']=='RUN' and t['status']=='READY'}
