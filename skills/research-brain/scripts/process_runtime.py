"""RB process-runtime reference: fixed hash workload under a real Linux filter.
Trusted single host exclusively owns DB, code, owner credentials and this API.
Worker gets bytes via pipes only. Not general agent execution or distributed auth.
"""
from contextlib import contextmanager
from pathlib import Path
import fcntl
import hashlib
import os
import threading
import time
from audit_gateway import ident, digest
from branch_gate import require, check_scope, GateDenied
from meaning_graph import short
from runtime_v2 import Runtime
from functools import wraps
from supervisor import launch, collect, terminate

PENDING = ('RESERVED','RUNNING')


def process_audited(fn):
    @wraps(fn)
    def call(self,actor,*args,**kw):
        try:return fn(self,actor,*args,**kw)
        except (GateDenied,ValueError):
            # Do not write through a closed host after another host can claim the DB.
            with self._lock:
                if not self._closed:
                    with self.graph.tx() as db:self._write(db,ident(actor),'process_denied',{},detail={'method':fn.__name__})
            raise
    return call


class ProcessRuntime(Runtime):
    def __init__(self,path,instance,owner,controller,reviewer,checkpoint=None,*,max_active=2):
        require(type(max_active)is int and 1<=max_active<=8,'invalid concurrency limit')
        self._lock=threading.RLock();self._active={};self._closed=False
        self._max_active=max_active
        # Exclusive trusted host. Does not protect against a privileged DBA or
        # another program ignoring the lock. Database parent must be private.
        self._fd=os.open(str(Path(path).resolve())+'.host.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(self._fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            super().__init__(path,instance,owner,controller,reviewer,checkpoint)
            with self.graph.tx() as db:
                pending={k:dict(v,status='UNCERTAIN',reason='host_restart') for k,v in self._jobs(db) if v['status'] in PENDING}
                if pending:
                    root=self._get(db,'root');root['intent']='STOP';root['epoch']+=1
                    self._write(db,self.owner,'recover_uncertain',dict(pending,root=root))
        except BaseException:
            os.close(self._fd);self._closed=True;raise

    @contextmanager
    def _guard(self):
        with self._lock:
            require(not self._closed,'host closed')
            yield

    def _jobs(self,db):
        import json
        return [(k,json.loads(v)) for k,v in db.execute("SELECT k,v FROM rb2_state WHERE k LIKE 'job:%'")]

    def _pending(self,db,task=None):
        return any(v['status'] in (*PENDING,'UNCERTAIN') and (task is None or v['task']==task) for _,v in self._jobs(db))

    def close(self):
        with self._lock:
            if self._closed:return
            if self._active:
                self.interrupt(self.owner,'STOP')
                raise RuntimeError('collectors must drain before closing host')
            os.close(self._fd);self._closed=True

    def __enter__(self):return self
    def __exit__(self,*exc):self.close()

    def dispatch(self,*args,**kw):
        with self._guard():return super().dispatch(*args,**kw)

    def claim(self,*args,**kw):
        with self._guard():return super().claim(*args,**kw)

    def proposal(self,actor,task,*args,**kw):
        with self._guard():
            with self.graph.tx() as db:require(not self._pending(db,task),'process job unsettled')
            return super().proposal(actor,task,*args,**kw)

    def review(self,*args,**kw):
        with self._guard():return super().review(*args,**kw)

    def complete(self,actor,task,lease,ref,*,finished=False):
        with self._guard():
            with self.graph.tx() as db:
                require(not self._pending(db,task),'process job unsettled')
                # A failed external attempt in the current round must not vanish
                # when a successful sibling result is submitted.
                require(not any(v['task']==task and v['lease']==lease and v['status']!='SUCCEEDED'
                                for _,v in self._jobs(db)),'failed process attempt in round')
            return super().complete(actor,task,lease,ref,finished=finished)

    def _spawn(self):
        return launch('hash')  # No caller-selectable executable, argv or probe mode.

    @process_audited
    def execute(self,actor,task,lease,request_id,operation,payload):
        if operation=='recall':
            with self._guard():
                task,request_id=map(ident,(task,request_id))
                key='job:op:'+str(len(task))+':'+task+':'+request_id
                with self.graph.tx() as db:
                    require(self._get(db,key)is None,'request already reserved by process operation')
                    require(not self._pending(db,task),'branch already executing')
                return super().execute(actor,task,lease,request_id,operation,payload)
        actor,task,request_id,operation=map(ident,(actor,task,request_id,operation))
        require(operation=='hash','unsupported process operation');short(payload,4096)
        ref='op:'+str(len(task))+':'+task+':'+request_id;key='job:'+ref
        fp=digest([actor,task,lease,operation,payload]);p=None
        with self._guard():
            with self.graph.tx() as db:
                root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
                require(lease==self._lease(root,t) and t['status']=='RUNNING','stale lease')
                check_scope(t['gate'],actor,operation,contract_revision=lease[2],goal_revision=root['goal'])
                old=self._get(db,key)
                if old is not None:
                    require(old['fingerprint']==fp,'request conflict')
                    self._write(db,actor,'process_replay',{},detail={'ref':key,'status':old['status']})
                    return dict(ref=ref,status=old['status'],replayed=True,sha=old.get('sha'))
                require(self._get(db,ref)is None,'request already used by another operation')
                require(len(self._active)<self._max_active,'concurrency capacity')
                require(not self._pending(db,task),'branch already executing')
                require(t['used']<t['budget'],'budget exhausted')
                job=dict(task=task,worker=actor,lease=list(lease),fingerprint=fp,status='RESERVED')
                t['used']+=1
                self._write(db,actor,'process_reserve',{'task:'+task:t,key:job})
            try:
                p=self._spawn();self._active[key]=(task,p)
                with self.graph.tx() as db:
                    job=dict(job,status='RUNNING',pid=p.pid)
                    self._write(db,actor,'process_start',{key:job})
            except BaseException:
                if p is not None:
                    terminate(p);p.stdin.close();p.stdout.close();self._active.pop(key,None)
                with self.graph.tx() as db:self._write(db,actor,'process_start_failure',{key:dict(job,status='FAILED',reason='spawn')})
                raise
        try:
            timeout=min(3.0,max(.001,t['deadline']-time.time()))
            outcome=collect(p,payload.encode('utf-8'),timeout=timeout,output_cap=512)
        except BaseException:
            terminate(p)
            with self._guard():
                with self.graph.tx() as db:
                    job=self._get(db,key)
                    if job['status'] in PENDING:self._write(db,actor,'process_collect_failure',{key:dict(job,status='FAILED',reason='collect')})
                self._active.pop(key,None)
            raise
        with self._guard():
            # Recheck human epoch and contract after execution, before result commit.
            try:
                with self.graph.tx() as db:
                    job=self._get(db,key);root,t=self._get(db,'root'),self._task(db,task)
                    if job['status'] not in PENDING:return dict(ref=ref,status=job['status'],replayed=False)
                    try:
                        self._eligible(root,t)
                        require(t['status']=='RUNNING' and self._lease(root,t)==lease,'stale finish')
                        check_scope(t['gate'],actor,operation,contract_revision=lease[2],goal_revision=root['goal'])
                    except GateDenied:
                        self._write(db,actor,'process_late_denied',{key:dict(job,status='CANCELLED',reason='lease_or_stop')})
                        return dict(ref=ref,status='CANCELLED',replayed=False)
                    # Independent trusted computation checks the fixed child result.
                    expected=hashlib.sha256(payload.encode()).hexdigest()
                    if outcome.status!='OK' or outcome.data!=expected.encode('ascii'):
                        t['status']='BLOCKED'
                        self._write(db,actor,'process_failed',{'task:'+task:t,key:dict(job,status='FAILED',reason=outcome.status if outcome.status!='OK' else 'mismatch',returncode=outcome.returncode)})
                        return dict(ref=ref,status='FAILED',replayed=False)
                    record=dict(task=task,worker=actor,lease=lease,operation='hash',fingerprint=fp,result=expected,sha=digest(expected),review=None)
                    self._write(db,actor,'process_finish',{key:dict(job,status='SUCCEEDED',sha=record['sha'],returncode=outcome.returncode),ref:record})
                    return dict(ref=ref,status='SUCCEEDED',sha=record['sha'],result=expected,replayed=False)
            finally:
                self._active.pop(key,None)

    def interrupt(self,actor,command,task=None):
        with self._guard():
            super().interrupt(actor,command,task)  # durable stop intent before signals
            selected=[(k,p) for k,(t,p) in self._active.items() if task is None or t==task]
            failed=[]
            for key,p in selected:
                try:terminate(p)
                except (OSError,TimeoutError):failed.append(key)
                except Exception:failed.append(key)
            with self.graph.tx() as db:
                changes={}
                for key,p in selected:
                    job=self._get(db,key)
                    if job['status'] in PENDING:
                        changes[key]=dict(job,status='UNCERTAIN' if key in failed else 'CANCELLED',reason='human_stop',returncode=p.poll())
                unresolved={k for k,v in self._jobs(db) if (task is None or v['task']==task) and changes.get(k,v)['status'] in (*PENDING,'UNCERTAIN')}
                self._write(db,actor,'process_stop_observed',changes,detail={'quiescent':not unresolved,'count':len(selected)})
            # Keep entries until collector has closed pipes; resume is fenced.
            return dict(intent=command,quiescent=not unresolved,stopped=len(selected)-len(failed),uncertain=len(unresolved))

    def resolve_uncertain(self,actor,task,request_id,*,note):
        require(actor==self.owner,'owner only');short(note,480)
        key='job:op:'+str(len(task))+':'+ident(task)+':'+ident(request_id)
        with self._guard(),self.graph.tx() as db:
            job=self._get(db,key);require(job is not None and job['status']=='UNCERTAIN' and key not in self._active,'not settled')
            root=self._get(db,'root');require(root['intent']!='RUN' or self._task(db,task)['intent']!='RUN','stop first')
            self._write(db,actor,'owner_reconcile',{key:dict(job,status='CANCELLED',reason='owner_reconciled')},detail={'note':note})

    def resume(self,actor,task=None):
        with self._guard():
            require(not any(task is None or t==task for t,p in self._active.values()),'collector still active')
            with self.graph.tx() as db:require(not self._pending(db,task),'uncertain process requires reconciliation')
            return super().resume(actor,task)
