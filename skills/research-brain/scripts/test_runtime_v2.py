import json
import sqlite3
import tempfile
import threading
from contextlib import closing
from unittest.mock import patch
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from branch_gate import GateDenied
from meaning_graph import packed
from meaning_graph_v2 import StrictGraph
from runtime_v2 import Runtime


class GraphTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'g.db';self.g=StrictGraph(self.path,'demo','root','reviewer')
        self.a=self.put('w','a','math','不变量和对称性',['invariant'])
        self.b=self.put('w','b','physics','相对运动',['motion'])
        for r in ('root','reviewer'):self.g.grant('w',r,source=True)
        self.g.register_evidence('w','proof',b'fixture evidence; not a theorem')

    def put(self,owner,uid,domain,text,features,expected=0):
        return self.g.put(owner,uid,expected=expected,domain=domain,summary=text,status='hypothesis',features=features,locator='fixture:'+uid,source=text.encode())

    def link(self,rid,kind,refs=None,evidence='proof'):
        self.g.propose('w',rid,refs or [self.a,self.b],kind=kind,rationale='test relation',conditions='NEGATIVE_WITNESS' if kind=='contradiction' else 'conditional',evidence=evidence)
        self.g.review('reviewer','w',rid,passed=True,note='workflow check')
        self.g.accept('root','w',rid)

    def test_parallel_edges_and_both_seeded(self):
        self.link('a','analogy');self.link('z','contradiction')
        for query in ('invariant','invariant motion','分析不变量'):
            p=self.g.event_recall('w',query,budget=4096)
            self.assertEqual({e['kind'] for e in p['relations']},{'analogy','contradiction'})
            self.assertIn(b'NEGATIVE_WITNESS',packed(p));self.assertFalse(p['more'])

    def test_budget_marks_omissions(self):
        self.link('a','analogy');self.link('z','contradiction')
        for budget in (160,512,800,1200,4096):
            p=self.g.event_recall('w','invariant',budget=budget)
            self.assertLessEqual(len(packed(p)),budget)
            if len(p['relations'])<2 or len(p['items'])<2:self.assertTrue(p['more'])
        p=self.g.event_recall('w','invariant',fanout=1,budget=4096)
        self.assertEqual([e['kind'] for e in p['relations']],['contradiction']);self.assertTrue(p['more'])

    def test_missing_and_corrupt_evidence(self):
        with self.assertRaises(ValueError):self.link('bad','equivalence',evidence='absent')
        self.link('a','analogy')
        with closing(sqlite3.connect(self.path)) as db, db:db.execute("UPDATE evidence_v2 SET data=? WHERE id='proof'",(b'bad',))
        p=self.g.event_recall('w','invariant',budget=4096)
        self.assertEqual(p['relations'],[]);self.assertTrue(p['more'])
        with self.assertRaises(ValueError):self.g.read_evidence('w','w','proof')

    def test_reviewer_needs_source_and_accept_rechecks(self):
        self.g.propose('w','r',[self.a,self.b],kind='analogy',rationale='fixture',conditions='conditional',evidence='proof')
        self.g.grant('w','reviewer',source=False)
        with self.assertRaises(PermissionError):self.g.review('reviewer','w','r',passed=True,note='check')
        self.g.grant('w','reviewer',source=True);self.g.review('reviewer','w','r',passed=True,note='check')
        self.g.grant('w','root',source=False)
        with self.assertRaises(PermissionError):self.g.accept('root','w','r')

    def test_permission_revocation_and_stale(self):
        secret=self.put('other','s','biology','private secret',['hidden'])
        baseline=self.g.event_recall('w','invariant',budget=4096)
        for r in ('w','root','reviewer'):self.g.grant('other',r,source=(r!='w'))
        self.link('s','analogy',[self.a,secret]);self.assertIn(b'private secret',packed(self.g.event_recall('w','invariant',budget=4096)))
        self.g.revoke('other','w');self.assertEqual(self.g.event_recall('w','invariant',budget=4096),baseline)
        self.link('r','contradiction');self.put('w','b','physics','new version',['motion'],expected=1)
        self.assertEqual(self.g.event_recall('w','invariant',budget=4096)['relations'],[])
        self.assertEqual(self.g.read_source('w',self.b),'相对运动'.encode())

    def test_restart_and_immutable_evidence(self):
        self.link('r','contradiction');p=self.g.event_recall('w','分析不变量',budget=4096)
        self.g=StrictGraph(self.path,'demo','root','reviewer');self.assertEqual(self.g.event_recall('w','分析不变量',budget=4096),p)
        with self.assertRaises(ValueError):self.g.register_evidence('w','proof',b'changed')

    def test_corrupt_endpoint_blocks_promotion(self):
        self.g.propose('w','r',[self.a,self.b],kind='analogy',rationale='fixture',conditions='conditional',evidence='proof')
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE units SET source=? WHERE id='b'",(b'bad',))
        with self.assertRaises(ValueError):self.g.review('reviewer','w','r',passed=True,note='check')

    def test_exact_relation_readback_and_revocation(self):
        self.link('z','contradiction')
        self.assertEqual(self.g.relation_details('root','w','z')['conditions'],'NEGATIVE_WITNESS')
        self.g.revoke('w','root')
        with self.assertRaises(ValueError):self.g.relation_details('root','w','z')


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'r.db';self.r=Runtime(self.path,'demo','owner','root','reviewer')

    def start(self,task='t',worker='w',rounds=3,budget=8,scopes=('hash',)):
        e=self.r.dispatch('root',task,worker,list(scopes),rounds=rounds,budget=budget)
        return self.r.claim(worker,task,e)

    def run_hash(self,lease,payload='one',req='r',task='t',worker='w',passed=True):
        op=self.r.execute(worker,task,lease,req,'hash',payload)
        self.r.review('reviewer',task,lease,op['ref'],passed=passed);return op

    def test_idempotent_concurrent_operation(self):
        l=self.start(budget=2)
        with ThreadPoolExecutor(max_workers=8) as ex:rs=list(ex.map(lambda _:self.r.execute('w','t',l,'same','hash','value'),range(24)))
        self.assertEqual(sum(not r['replayed'] for r in rs),1)
        self.assertEqual(self.r.snapshot('root')['task:t']['used'],1)
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'same','hash','different')
        self.assertTrue(self.r.verify())

    def test_state_reconstruction_and_external_tip(self):
        self.start();tip=self.r.tip('owner');self.assertTrue(self.r.verify(tip))
        with closing(sqlite3.connect(self.path)) as db, db:db.execute("UPDATE rb2_state SET v='{}' WHERE k='task:t'")
        self.assertFalse(self.r.verify(tip))
        with self.assertRaises(GateDenied):Runtime(self.path,'demo','owner','root','reviewer',checkpoint=tip)

    def test_global_stop_restart_and_branch_precedence(self):
        l=self.start();self.start('other','v');self.r.interrupt('owner','PAUSE','other');self.r.interrupt('owner','STOP')
        self.r=Runtime(self.path,'demo','owner','root','reviewer');self.assertEqual(self.r.ready('root'),[])
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'old','hash','a')
        with self.assertRaises(GateDenied):self.r.dispatch('root','new','w',['hash'])
        with self.assertRaises(GateDenied):self.r.resume('root')
        with self.assertRaises(GateDenied):self.r.resume('owner','other')
        ready=self.r.resume('owner');self.assertIn('t',ready);self.assertNotIn('other',ready)
        self.assertEqual(self.r.snapshot('root')['task:other']['intent'],'PAUSE')

    def test_proposal_and_execution_revision_same_transaction(self):
        l=self.start();op=self.r.execute('w','t',l,'r','hash','example')
        p=dict(kind='discover',proposal_id='p',goal_revision=1,problem='needs recall',impact='local',requested_scope='recall',evidence_ref=op['ref'])
        with self.assertRaises(GateDenied):self.r.proposal('w','t',l,dict(p,evidence_ref='missing'),expected_revision=0)
        self.r.proposal('w','t',l,p,expected_revision=0)
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'no','recall','topic')
        d=dict(kind='decide',proposal_id='p',decision='APPROVE',reason='scope check',approved_scope='recall')
        new=self.r.proposal('root','t',l,d,expected_revision=1)
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'stale','recall','topic')
        self.assertEqual(self.r.execute('w','t',new,'yes','recall','topic')['result']['schema'],'RB-MEANING/2')
        self.assertTrue(self.r.verify())

    def test_completion_trigger_restart_and_round_bound(self):
        l=self.start(rounds=2);a=self.run_hash(l);e=self.r.complete('root','t',l,a['ref']);self.assertIsNotNone(e)
        self.r=Runtime(self.path,'demo','owner','root','reviewer');self.assertEqual(self.r.ready('root'),[('t',e)])
        l=self.r.claim('w','t',e);b=self.run_hash(l,'two','r2');self.assertIsNone(self.r.complete('root','t',l,b['ref']))
        self.assertEqual(self.r.snapshot('root')['task:t']['status'],'EXHAUSTED')
        self.assertEqual(self.r.ready('root'),[])

    def test_stop_completion_race(self):
        for i in range(40):
            task=f't{i}';l=self.start(task=task);a=self.run_hash(l,task=task)
            bar=threading.Barrier(2)
            def stop():bar.wait();self.r.interrupt('owner','STOP',task)
            def finish():
                bar.wait()
                try:self.r.complete('root',task,l,a['ref'])
                except GateDenied:pass
            with ThreadPoolExecutor(max_workers=2) as ex:
                x,y=ex.submit(stop),ex.submit(finish);x.result();y.result()
            self.assertNotIn(task,dict(self.r.ready('root')))
        self.assertTrue(self.r.verify())

    def test_nonconsecutive_repeated_results_and_failed_review(self):
        l=self.start(rounds=4)
        for i,p in enumerate(('a','b','a')):
            o=self.run_hash(l,p,str(i));e=self.r.complete('root','t',l,o['ref'])
            if i<2:l=self.r.claim('w','t',e)
        self.assertIsNone(e);self.assertEqual(self.r.snapshot('root')['task:t']['status'],'BLOCKED')
        l=self.start('fail');a=self.run_hash(l,task='fail',passed=False);self.assertIsNone(self.r.complete('root','fail',l,a['ref']))

    def test_cannot_hide_negative_or_self_review(self):
        l=self.start();a=self.run_hash(l,'one','r1');self.run_hash(l,'two','r2',passed=False)
        with self.assertRaises(GateDenied):self.r.review('w','t',l,a['ref'],passed=True)
        self.assertIsNone(self.r.complete('root','t',l,a['ref']));self.assertEqual(self.r.snapshot('root')['task:t']['status'],'BLOCKED')

    def test_private_recall_not_promoted_to_ledger(self):
        l=self.start(scopes=('hash','recall'))
        g=self.r.graph;g.put('w','p',expected=0,domain='math',summary='private-content-12345',status='hypothesis',features=['secret'],locator='fixture:p',source=b'raw private')
        op=self.r.execute('w','t',l,'read','recall','secret');self.assertIn(b'private-content-12345',packed(op))
        self.assertNotIn(b'private-content-12345',packed(self.r.snapshot('root')))
        with closing(sqlite3.connect(self.path)) as db, db:self.assertNotIn('private-content-12345',''.join(r[0] for r in db.execute('SELECT body FROM rb2_events')))
        with self.assertRaises(GateDenied):self.r.review('reviewer','t',l,op['ref'],passed=True)
        self.assertNotIn('result',self.r.execute('w','t',l,'read','recall','secret'))

    def test_wrong_worker_and_op_scope(self):
        l=self.start()
        for actor,op in (('other','hash'),('w','recall')):
            with self.assertRaises(GateDenied):self.r.execute(actor,'t',l,'r',op,'x')
        self.assertEqual(self.r.snapshot('root')['task:t']['used'],0)
        self.assertTrue(self.r.verify())

    def test_transaction_failure_leaves_no_result_or_continuation(self):
        l=self.start();before=self.r.snapshot('root');original=self.r._write
        def crash(*args,**kwargs):
            original(*args,**kwargs)
            raise RuntimeError('synthetic crash before commit')
        with patch.object(self.r,'_write',side_effect=crash):
            with self.assertRaises(RuntimeError):self.r.execute('w','t',l,'r','hash','a')
        self.assertEqual(self.r.snapshot('root'),before)
        a=self.run_hash(l);before=self.r.snapshot('root')
        with patch.object(self.r,'_write',side_effect=crash):
            with self.assertRaises(RuntimeError):self.r.complete('root','t',l,a['ref'])
        self.r=Runtime(self.path,'demo','owner','root','reviewer')
        self.assertEqual(self.r.snapshot('root'),before);self.assertEqual(self.r.ready('root'),[])
        self.assertIsNotNone(self.r.complete('root','t',l,a['ref']))
        self.assertTrue(self.r.verify())

    def test_event_driven_bounded_sequence(self):
        e=self.r.dispatch('root','t','w',['hash','recall'],rounds=3,budget=6)
        self.r.graph.put('w','a',expected=0,domain='math',summary='不变量',status='hypothesis',features=['invariant'],locator='fixture:a',source=b'original')
        count=0
        while e is not None:
            l=self.r.claim('w','t',e);count+=1
            read=self.r.execute('w','t',l,'query'+str(count),'recall','请检查不变量')
            self.assertEqual(len(read['result']['items']),1)
            result=self.run_hash(l,'result'+str(count),'result'+str(count))
            e=self.r.complete('root','t',l,result['ref'])
        self.assertEqual(count,3);self.assertEqual(self.r.ready('root'),[])

    def test_stop_vs_execute_and_stale_after_resume(self):
        l=self.start();bar=threading.Barrier(2)
        def stop():bar.wait();self.r.interrupt('owner','STOP')
        def work():
            bar.wait()
            try:self.r.execute('w','t',l,'one','hash','work')
            except GateDenied:pass
        with ThreadPoolExecutor(max_workers=2) as ex:
            a,b=ex.submit(stop),ex.submit(work);a.result();b.result()
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'late','hash','late')
        ready=self.r.resume('owner');new=self.r.claim('w','t',ready['t'])
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'old','hash','stale')
        self.assertFalse(self.r.execute('w','t',new,'new','hash','fresh')['replayed'])


if __name__=='__main__':unittest.main()
