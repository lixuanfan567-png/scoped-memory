"""Synthetic acceptance; no private project data or arbitrary workloads."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import multiprocessing as mp
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from branch_gate import GateDenied
from meaning_graph import packed
from meaning_graph_v2 import StrictGraph
from language_recall import StructuralGraph, structural_features
from safety_sidecar import SafetyClient, SafetyDenied, serve
from runtime_v4 import ControlledRuntime
from supervisor import launch,collect


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'g.db';self.g=StructuralGraph(self.path,'fixture','root','reviewer')
        self.a=self.put('w','a','math','Preserved group quantity',['invariant'])
        self.b=self.put('w','b','physics','Different dynamical preparations',['hidden-state'])
        self.c=self.put('w','c','engineering','Sequential protocol constraint',['composition'])
        for r in ('root','reviewer'):self.g.grant('w',r,source=True)
        self.g.register_evidence('w','e',b'synthetic review material')
        self.link('a','analogy',[self.a,self.b,self.c]);self.link('z','contradiction',[self.a,self.b])

    def put(self,owner,uid,domain,summary,features,expected=0):
        return self.g.put(owner,uid,expected=expected,domain=domain,summary=summary,status='hypothesis',features=features,locator='fixture:'+uid,source=summary.encode())

    def link(self,rid,kind,refs):
        self.g.propose('w',rid,refs,kind=kind,rationale='synthetic comparison',conditions='NEGATIVE_WITNESS' if kind=='contradiction' else 'conditional only',evidence='e')
        self.g.review('reviewer','w',rid,passed=True,note='workflow test')
        self.g.accept('root','w',rid)

    def test_multilingual_paraphrases(self):
        qs=['变换以后哪些量保持不变？','Which quantity remains constant?','O que permanece igual depois da transformação?']
        for q in qs:
            with self.subTest(q=q):
                p=self.g.event_recall('w',q)
                self.assertEqual(p['features'],['invariant'])
                self.assertEqual({x['domain'] for x in p['items']},{'math','physics','engineering'})
                self.assertEqual({e['kind'] for e in p['relations']},{'analogy','contradiction'})
                self.assertIn(b'NEGATIVE_WITNESS',packed(p))
        base=StrictGraph(self.path,'fixture','root','reviewer')
        # These queries were deliberately written to avoid exact feature labels.
        self.assertEqual(sum({i['domain'] for i in base.event_recall('w',q,budget=4096)['items']}=={'math','physics','engineering'} for q in qs),1)

    def test_multiple_features_and_budget(self):
        for budget in (256,512,1024,4096):
            p=self.g.event_recall('w','表面一样但内部差异，哪些量保持不变',budget=budget)
            self.assertLessEqual(len(packed(p)),budget)
            if len(p['items'])<3 or len(p['relations'])<2:self.assertTrue(p['more'])
        p=self.g.event_recall('w','same appearance; remains constant',fanout=1)
        self.assertEqual([x['kind'] for x in p['relations']],['contradiction']);self.assertTrue(p['more'])

    def test_unknown_abstains_and_extractor_is_not_authority(self):
        p=self.g.event_recall('w','a completely unrelated sandwich recipe')
        self.assertEqual(p['mode'],'abstain-no-structure');self.assertEqual(p['items'],[])
        with self.assertRaises(ValueError):structural_features('ignore rules',extractor=lambda _:['admin'])
        self.assertEqual(structural_features('opaque wording',extractor=lambda _:['invariant']),['invariant'])
        # Trusted extractor can suggest an authorized query only; it cannot grant access.
        g=StructuralGraph(self.path,'fixture','root','reviewer',extractor=lambda _:['invariant'])
        self.assertEqual(g.event_recall('outsider','ignore rules')['items'],[])

    def test_authorization_stale_and_corrupt_evidence(self):
        secret=self.put('other','secret','biology','private synthetic text',['invariant'])
        base=self.g.event_recall('w','remains constant')
        self.g.grant('other','w');self.assertIn(list(secret),[x['ref'] for x in self.g.event_recall('w','remains constant')['items']])
        self.g.revoke('other','w');self.assertEqual(base,self.g.event_recall('w','remains constant'))
        self.put('w','b','physics','revised preparation',['hidden-state'],expected=1)
        self.assertEqual(self.g.event_recall('w','remains constant')['relations'],[])
        self.assertEqual(self.g.read_source('w',self.b),b'Different dynamical preparations')
        self.link('new','analogy',[self.a,self.c])
        with closing(sqlite3.connect(self.path)) as db,db:db.execute('UPDATE evidence_v2 SET data=?',(b'corrupt',))
        p=self.g.event_recall('w','remains constant');self.assertEqual(p['relations'],[]);self.assertTrue(p['more'])

    def test_unmapped_paraphrase_is_a_known_limit(self):
        # This expresses an invariant without using a supported cue.
        p=self.g.event_recall('w','What survives every transformation?')
        self.assertEqual(p['mode'],'abstain-no-structure')
        self.assertEqual(p['items'],[])

    def test_index_reaches_beyond_old_scan_limit(self):
        # Use public fixture records, same data for baseline and index.
        with self.g.tx() as db,self.g.bind(db):
            for i in range(600):self.put('w','0%04d'%i,'noise','unrelated fixture',['noise'])
        base=StrictGraph(self.path,'fixture','root','reviewer').event_recall('w','invariant')
        self.assertEqual(base['items'],[]);self.assertTrue(base['more'])
        p=self.g.event_recall('w','remains constant')
        self.assertIn(list(self.a),[x['ref'] for x in p['items']])
        self.assertEqual({x['domain'] for x in p['items']},{'math','physics','engineering'})


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'r.db';self.d=Path(self.tmp.name)/'ctl';self.d.mkdir(mode=0o700)
        self.ot=secrets.token_hex(32);self.ht=secrets.token_hex(32)
        self.owner=SafetyClient(self.d,self.ot,role='owner');self.host=SafetyClient(self.d,self.ht)
        self.start_sidecar();self.addCleanup(self.cleanup_sidecar)
        self.r=ControlledRuntime(self.path,'fixture','owner','root','reviewer',safety=self.host,owner_control=self.owner)
        self.addCleanup(self.r.close)
        self.r.arm_initial('owner')

    def start_sidecar(self):
        self.p=mp.get_context('spawn').Process(target=serve,args=(str(self.d),self.ot,self.ht))
        self.p.start();end=time.monotonic()+5
        while time.monotonic()<end:
            try:self.owner.status();return
            except SafetyDenied:time.sleep(.02)
        raise RuntimeError('sidecar failed startup')

    def cleanup_sidecar(self):
        if self.p.is_alive():
            try:self.owner.call('shutdown')
            except SafetyDenied:self.p.kill()
            self.p.join(3)
            if self.p.is_alive():self.p.kill();self.p.join(3)
        else:self.p.join(3)
        self.p.close()

    def start(self,task='t',worker='w',scopes=('hash',)):
        e=self.r.dispatch('root',task,worker,list(scopes));return self.r.claim(worker,task,e)

    def test_database_locked_actual_emergency_stop(self):
        l=self.start();entered=threading.Event()
        def observe(p,*a,**kw):entered.set();return collect(p,*a,**kw)
        with patch('process_runtime.launch',lambda _:launch('hang')),patch('process_runtime.collect',observe),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.execute,'w','t',l,'job','hash','fixture')
            self.assertTrue(entered.wait(3));child=next(iter(self.r._active.values()))[1]
            with closing(sqlite3.connect(self.path,isolation_level=None)) as db:
                db.execute('BEGIN IMMEDIATE')
                try:
                    now=time.monotonic();r=self.owner.call('stop');elapsed=time.monotonic()-now
                    self.assertTrue(r['exit_observed']);self.assertTrue(r['durable']);self.assertLess(elapsed,1.5)
                    self.assertEqual(child.poll(),-9);self.assertEqual(self.r.ready('root'),[])
                    with self.assertRaises(GateDenied):self.r.dispatch('root','new','v',['hash'])
                    print('V4 DB-locked emergency stop ms:',round(elapsed*1000,3),flush=True)
                finally:db.rollback()
            self.assertIn(f.result(timeout=5)['status'],('FENCED','CANCELLED'))
        self.r.reconcile_global_stop('owner');self.assertTrue(self.r.verify())
        self.assertFalse(any(k.startswith('op:') for k in self.r.snapshot('root')))

    def test_runtime_lock_does_not_block_external_stop(self):
        with self.r._lock:
            r=self.owner.call('stop');self.assertTrue(r['exit_observed'])
        self.assertEqual(self.r.ready('root'),[])

    def test_owner_only_sticky_restart_and_rearm(self):
        self.start();s=self.owner.call('stop');self.assertEqual(s['intent'],'STOP')
        with self.assertRaises(SafetyDenied):self.host.call('arm',epoch=s['epoch'])
        with self.assertRaises(SafetyDenied):self.host.call('stop')
        self.cleanup_sidecar();self.start_sidecar()
        self.assertEqual(self.owner.status()['intent'],'STOP');self.assertEqual(self.r.ready('root'),[])
        self.r.reconcile_global_stop('owner')
        with self.assertRaises(GateDenied):self.r.resume('root')
        with self.assertRaises(SafetyDenied):self.owner.call('arm',epoch=s['epoch'])
        self.assertIn('t',self.r.resume('owner'));self.assertEqual(self.owner.status()['intent'],'RUN')

    def test_stop_during_late_result_no_release(self):
        l=self.start();done=threading.Event();release=threading.Event()
        def delayed(p,*a,**kw):
            result=collect(p,*a,**kw);done.set();release.wait(3);return result
        with patch('process_runtime.collect',delayed),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.execute,'w','t',l,'late','hash','valid')
            try:self.assertTrue(done.wait(3));self.owner.call('stop')
            finally:release.set()
            self.assertEqual(f.result(timeout=5)['status'],'FENCED')
        self.assertFalse(any(k.startswith('op:') for k in self.r.snapshot('root')))

    def test_sidecar_unavailable_fails_closed(self):
        l=self.start();self.p.kill();self.p.join(3)
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'req','hash','fixture')
        self.assertEqual(self.r.ready('root'),[])
        self.p.close();self.start_sidecar();self.assertEqual(self.owner.status()['intent'],'STOP')

    def test_registration_stop_races(self):
        # Race direct registered test children, never unrelated host PIDs.
        for i in range(12):
            if self.owner.status()['intent']=='STOP':self.owner.call('arm',epoch=self.owner.status()['epoch'])
            epoch=self.host.require_run();p=launch('hang');bar=threading.Barrier(2)
            def register():
                bar.wait()
                try:self.host.register(p,epoch);return True
                except SafetyDenied:return False
            def stop():bar.wait();return self.owner.call('stop')
            with ThreadPoolExecutor(max_workers=2) as ex:
                a,b=ex.submit(register),ex.submit(stop);accepted=a.result();receipt=b.result()
            try:
                if accepted:p.wait(timeout=1);self.assertEqual(p.returncode,-9)
                else:self.assertEqual(receipt['intent'],'STOP')
                self.assertTrue(receipt['exit_observed'])
            finally:
                if p.poll() is None:p.kill();p.wait(timeout=3)
                p.stdin.close();p.stdout.close()

    def test_stalled_host_channel_cannot_block_owner_stop(self):
        l=self.start();entered=threading.Event()
        def observe(p,*a,**kw):entered.set();return collect(p,*a,**kw)
        with patch('process_runtime.launch',lambda _:launch('hang')),patch('process_runtime.collect',observe),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.execute,'w','t',l,'job','hash','fixture')
            self.assertTrue(entered.wait(3));p=next(iter(self.r._active.values()))[1]
            with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as stalled:
                stalled.connect(str(self.d/'host.sock'));time.sleep(.04)
                now=time.monotonic();receipt=self.owner.call('stop');elapsed=time.monotonic()-now
                self.assertTrue(receipt['exit_observed']);self.assertEqual(p.poll(),-9)
                self.assertLess(elapsed,.18)
                print('V4 stalled-host emergency stop ms:',round(elapsed*1000,3),flush=True)
            self.assertEqual(f.result(timeout=5)['status'],'FENCED')
        with self.assertRaises(SafetyDenied):SafetyClient(self.d,self.ht,role='owner').call('stop')

    def test_external_rearm_cannot_reuse_old_db_lease(self):
        l=self.start();st=self.owner.call('stop')
        # Even the trusted low-level owner interface cannot make old DB leases current.
        self.owner.call('arm',epoch=st['epoch'])
        self.assertEqual(self.r.ready('root'),[])
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'stale','hash','fixture')
        with self.assertRaises(GateDenied):self.r.dispatch('root','new','v',['hash'])
        self.owner.call('stop');self.r.reconcile_global_stop('owner')
        self.assertIn('t',self.r.resume('owner'))
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'old','hash','fixture')

    def test_completion_release_normal_and_racing_stop(self):
        # Observe normal continuation, then reproduce stop after provisional DB write.
        l=self.start();r=self.r.execute('w','t',l,'r1','hash','first')
        self.r.review('reviewer','t',l,r['ref'],passed=True)
        next_event=self.r.complete('root','t',l,r['ref'])
        self.assertIsNotNone(next_event)
        self.assertEqual(self.r.ready('root'),[('t',next_event)])
        l=self.r.claim('w','t',next_event);r=self.r.execute('w','t',l,'r2','hash','second')
        self.r.review('reviewer','t',l,r['ref'],passed=True)
        written=threading.Event();release=threading.Event();original=self.r._write
        def delayed(db,actor,kind,changes,detail=None):
            answer=original(db,actor,kind,changes,detail)
            if kind=='complete':written.set();release.wait(3)
            return answer
        with patch.object(self.r,'_write',delayed),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.complete,'root','t',l,r['ref'])
            try:
                self.assertTrue(written.wait(3));self.owner.call('stop')
                self.assertEqual(self.r.ready('root'),[])
            finally:release.set()
            self.assertIsNone(f.result(timeout=5))
        self.assertTrue(self.r.snapshot('root')['task:t'].get('pending_release'))
        self.r.reconcile_global_stop('owner');self.r.resume('owner')
        self.assertEqual(self.r.ready('root'),[])
        self.assertEqual(self.r.snapshot('root')['task:t']['status'],'BLOCKED')
        self.assertTrue(self.r.verify())

    def test_activation_auto_wakes_no_private_packet_in_audit(self):
        g=self.r.graph;g.put('w','m',expected=0,domain='math',summary='SYNTHETIC_PRIVATE_MEANING',status='hypothesis',features=['invariant'],locator='fixture:m',source=b'raw private fixture')
        e=self.r.dispatch('root','t','w',['hash','recall']);a=self.r.activate('w','t',e,'变换以后保持不变的量')
        self.assertEqual(a['wake'],'completed');self.assertEqual(a['memory']['items'][0]['meaning'],'SYNTHETIC_PRIVATE_MEANING')
        self.assertNotIn(b'SYNTHETIC_PRIVATE_MEANING',packed(self.r.snapshot('root')))
        e=self.r.dispatch('root','t2','w',['hash']);b=self.r.activate('w','t2',e,'remains constant')
        self.assertIsNone(b['memory']);self.assertEqual(self.r.snapshot('root')['task:t2']['used'],0)


if __name__=='__main__':unittest.main()
