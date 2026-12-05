"""V4 integration: independent global stop for V3 fixed workloads.
Separate control and database domains: release is fenced; DB reconciliation is
explicit. No claim of an atomic transaction spanning the socket and SQLite.
"""
from contextvars import ContextVar
from process_runtime import ProcessRuntime, PENDING
from safety_sidecar import SafetyDenied
from branch_gate import GateDenied, require
from supervisor import terminate
from language_recall import StructuralGraph


class ControlledRuntime(ProcessRuntime):
    def __init__(self,path,instance,owner,controller,reviewer,*,safety,owner_control,**kw):
        self.safety=safety;self.owner_control=owner_control
        self._execution_epoch=ContextVar("safety_execution_epoch",default=None)
        super().__init__(path,instance,owner,controller,reviewer,**kw)
        try:self.graph=StructuralGraph(path,instance,controller,reviewer)
        except BaseException:self.close();raise

    def _permit(self):
        try:return self.safety.require_run()
        except SafetyDenied as e:raise GateDenied('independent control stopped/unavailable') from e

    def _eligible(self,root,t):
        require(root.get("safety_epoch")==self._permit(),"unbound control epoch")
        require(not t.get("pending_release"),"completion has no release confirmation")
        return super()._eligible(root,t)

    def _write(self,db,actor,kind,changes,detail=None):
        if kind in ('dispatch','claim','proposal','review','complete','execute','process_reserve','process_finish'):
            root=self._get(db,"root")
            epoch=self._permit()
            require(root.get("safety_epoch")==epoch,"unbound control epoch")
            if kind=="complete":
                # A DB commit alone must not authorize the next round.
                changes=dict(changes)
                for key,value in changes.items():
                    if key.startswith("task:"):
                        changes[key]=dict(value,pending_release=epoch)
        return super()._write(db,actor,kind,changes,detail)

    def _spawn(self):
        epoch=self._execution_epoch.get()
        require(epoch is not None and epoch==self._permit(),"stale execution epoch")
        p=super()._spawn()
        try:self.safety.register(p,epoch);return p
        except BaseException:
            terminate(p);p.stdin.close();p.stdout.close();raise

    def ready(self,actor):
        try:
            epoch=self._permit()
            with self.graph.tx() as db:
                require(self._get(db,"root").get("safety_epoch")==epoch,"unbound control epoch")
            items=super().ready(actor)
            with self.graph.tx() as db:
                items=[item for item in items if not self._task(db,item[0]).get("pending_release")]
            return items if self._permit()==epoch else []
        except GateDenied:return []

    def dispatch(self,*a,**kw):self._permit();return super().dispatch(*a,**kw)

    def execute(self,*a,**kw):
        epoch=self._permit();token=self._execution_epoch.set(epoch)
        try:r=super().execute(*a,**kw)
        finally:self._execution_epoch.reset(token)
        try:current=self._permit()
        except GateDenied:current=None
        if current!=epoch:
            # The DB may contain a candidate from a racing commit, but do not
            # deliver its payload; the root epoch is invalidated on reconciliation.
            return dict(ref=r.get('ref'),status='FENCED',replayed=r.get('replayed',False))
        return r

    def complete(self,actor,task,lease,ref,*,finished=False):
        with self._guard():
            epoch=self._permit()
            r=super().complete(actor,task,lease,ref,finished=finished)
            try:
                with self.graph.tx() as db:
                    t=self._task(db,task);root=self._get(db,'root')
                    require(t.get('pending_release')==epoch and root.get('safety_epoch')==epoch and self._permit()==epoch,'completion release fenced')
                    # The independent gate response is the release authorization.
                    # A crash before this transaction commits leaves a pending marker.
                    t.pop('pending_release')
                    self._write(db,actor,'completion_release',{'task:'+task:t})
                return r if self._permit()==epoch else None
            except GateDenied:return None

    def _quarantine_pending_releases(self,actor):
        require(actor==self.owner and self.owner_control.status()['intent']=='STOP','stop and owner required')
        with self._guard(),self.graph.tx() as db:
            import json
            changes={}
            for key,value in db.execute("SELECT k,v FROM rb2_state WHERE k LIKE 'task:%'"):
                t=json.loads(value)
                if t.get('pending_release'):
                    t['fenced_completion']=t.pop('pending_release')
                    t['status']='BLOCKED';t['blocked_reason']='completion not released before independent stop'
                    changes[key]=t
            if changes:self._write(db,actor,'quarantine_unreleased_completions',changes)

    def interrupt(self,actor,command,task=None):
        require(actor==self.owner and command in ('PAUSE','STOP','EMERGENCY_STOP'),'owner control only')
        if task is None:self.owner_control.call('stop')
        return super().interrupt(actor,command,task)

    def reconcile_global_stop(self,actor):
        require(actor==self.owner,'owner only')
        require(self.owner_control.status()['intent']=='STOP','stop sidecar first')
        receipt=super().interrupt(actor,'STOP')
        with self._guard(),self.graph.tx() as db:
            changes={k:dict(v,status='UNCERTAIN',reason='independent_stop_reconcile')
                     for k,v in self._jobs(db) if v['status'] in PENDING and k not in self._active}
            if changes:self._write(db,actor,'independent_stop_reconcile',changes)
        self._quarantine_pending_releases(actor)
        return receipt

    def _bind_and_arm(self,actor,stop_state):
        # Record the next external epoch while the independent latch is closed.
        # A crash between domains fails closed; explicit reconciliation is needed.
        require(actor==self.owner and stop_state['intent']=='STOP' and stop_state['live']==0,'owner reconciliation required')
        with self._guard(),self.graph.tx() as db:
            root=self._get(db,'root');require(root['intent']=='RUN','DB not prepared for resume')
            root['safety_epoch']=stop_state['epoch']+1
            self._write(db,actor,'bind_safety_epoch',{'root':root})
        self.owner_control.call('arm',epoch=stop_state['epoch'])

    def arm_initial(self,actor):
        require(actor==self.owner,'owner only')
        with self._guard(),self.graph.tx() as db:
            root=self._get(db,'root')
            require('safety_epoch' not in root and not db.execute("SELECT 1 FROM rb2_state WHERE k LIKE 'task:%'").fetchone(),'initial arm only on empty instance')
        self._bind_and_arm(actor,self.owner_control.status())

    def resume(self,actor,task=None):
        require(actor==self.owner,'owner only')
        if task is not None:
            self._permit();return super().resume(actor,task)
        s=self.owner_control.status()
        require(s['intent']=='STOP' and s['live']==0,'independent stop not quiescent')
        self._quarantine_pending_releases(actor)
        r=super().resume(actor,task) # DB transition first; external gate still closed.
        self._bind_and_arm(actor,s) # stale STOP defeats racing rearm.
        return r

    def activate(self,actor,task,event,task_text):
        """Trusted scheduler entry: claim then automatically wake on task text.
        No periodic polling; scope, budget and identity still enforced.
        The caller supplies the actual task text, not preselected query features.
        """
        from meaning_graph import short
        short(task_text,4096)
        epoch=self._permit();lease=self.claim(actor,task,event)
        with self.graph.tx() as db:
            t=self._task(db,task)
            allowed='recall' in t['gate']['approved_scopes']
        packet=None
        if allowed:
            r=self.execute(actor,task,lease,'wake:'+str(lease[3]),'recall',task_text)
            packet=r.get('result')
        require(self._permit()==epoch,'activation fenced')
        return dict(lease=lease,memory=packet,wake='completed' if packet is not None else 'no-authorized-packet')
