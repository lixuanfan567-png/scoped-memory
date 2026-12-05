"""Two-phase semantic advisory integration for the trusted V4 host.
No provider invocation inside a DB transaction or automatic egress. Model
input/output is not authority. Provider cancellation is a separate deployment gate.
"""
from audit_gateway import ident, digest
from branch_gate import require, check_scope, GateDenied
from runtime_v4 import ControlledRuntime
from semantic_bridge import SemanticGraph


class SemanticRuntime(ControlledRuntime):
    def __init__(self,path,instance,owner,controller,reviewer,**kw):
        super().__init__(path,instance,owner,controller,reviewer,**kw)
        try:
            self.graph=SemanticGraph(path,instance,controller,reviewer)
            with self.graph.tx() as db:
                import json
                pending={k:dict(json.loads(v),status='ABANDONED') for k,v in db.execute("SELECT k,v FROM rb2_state WHERE k LIKE 'semantic:%'") if json.loads(v)['status']=='PENDING'}
                if pending:self._write(db,self.owner,'semantic_abandon_restart',pending)
        except BaseException:self.close();raise

    @staticmethod
    def _key(task,request):return 'semantic:'+str(len(task))+':'+task+':'+request

    def _semantic_scope(self,db,actor,task,lease):
        root,t=self._get(db,'root'),self._task(db,task);self._eligible(root,t)
        require(t['status']=='RUNNING' and lease==self._lease(root,t),'stale semantic lease')
        check_scope(t['gate'],actor,'recall',contract_revision=lease[2],goal_revision=root['goal'])
        require(not self._pending(db,task),'branch process unsettled')
        return root,t

    def _has_semantic(self,db,task,lease):
        import json
        prefix='semantic:'+str(len(task))+':'+task+':'
        return any(r['lease']==lease and r['status']=='PENDING' for r in (json.loads(v) for (v,) in db.execute('SELECT v FROM rb2_state WHERE substr(k,1,?)=?',(len(prefix),prefix))))

    def begin_semantic(self,actor,task,lease,request,text,*,budget=8192):
        """Host may send the returned bounded packet to a separately approved model.
        It MUST NOT pass actor authority, lease, database handles, or credentials.
        """
        actor,task,request=map(ident,(actor,task,request));key=self._key(task,request)
        with self._guard(),self.graph.tx() as db,self.graph.bind(db):
            root,t=self._semantic_scope(db,actor,task,lease)
            require(self._get(db,key)is None,'duplicate semantic request')
            require(not self._has_semantic(db,task,lease),'semantic request already pending')
            require(t['used']<t['budget'],'budget exhausted')
            packet=self.graph.prepare(actor,text,budget=budget)
            rec=dict(task=task,worker=actor,lease=list(lease),epoch=root['safety_epoch'],packet_sha=digest(packet),status='PENDING')
            t['used']+=1
            self._write(db,actor,'semantic_begin',{'task:'+task:t,key:rec})
        require(self._permit()==rec['epoch'],'semantic request fenced')
        return packet

    def finish_semantic(self,actor,task,lease,request,packet,model_output,*,budget=8192):
        """Accept one untrusted response, never commit it as scientific evidence."""
        actor,task,request=map(ident,(actor,task,request));key=self._key(task,request)
        with self._guard(),self.graph.tx() as db,self.graph.bind(db):
            root,t=self._semantic_scope(db,actor,task,lease);rec=self._get(db,key)
            require(isinstance(rec,dict) and rec['status']=='PENDING' and rec['worker']==actor and rec['lease']==lease and rec['epoch']==root['safety_epoch'] and rec['packet_sha']==digest(packet),'stale or mismatched model response')
            result=self.graph.advise(actor,packet,model_output,budget=budget)
            require(self._permit()==rec['epoch'],'semantic output fenced')
            rec=dict(rec,status='ADVISED',result_sha=digest(result))
            # Raw packet/response and private advisory output are never copied to root audit.
            self._write(db,actor,'semantic_finish',{key:rec})
        require(self._permit()==rec['epoch'],'semantic delivery fenced')
        return result

    def abandon_semantic(self,actor,task,lease,request):
        actor,task,request=map(ident,(actor,task,request));key=self._key(task,request)
        with self._guard(),self.graph.tx() as db:
            rec=self._get(db,key)
            require(isinstance(rec,dict) and rec['status']=='PENDING' and (actor==self.owner or actor==rec['worker']) and rec['lease']==lease,'invalid abandon request')
            self._write(db,actor,'semantic_abandon',{key:dict(rec,status='ABANDONED')})

    def complete(self,actor,task,lease,ref,*,finished=False):
        with self._guard():
            with self.graph.tx() as db:require(not self._has_semantic(db,task,lease),'semantic response unsettled')
            return super().complete(actor,task,lease,ref,finished=finished)

    def _write(self,db,actor,kind,changes,detail=None):
        if kind in ('semantic_begin','semantic_finish'):
            require(self._get(db,'root')['safety_epoch']==self._permit(),'semantic epoch fenced')
        return super()._write(db,actor,kind,changes,detail)
