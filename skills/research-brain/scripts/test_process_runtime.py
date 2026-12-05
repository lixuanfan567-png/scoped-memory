"""Synthetic controlled Linux process and runtime acceptance tests."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from audit_gateway import digest
from branch_gate import GateDenied
from process_runtime import ProcessRuntime
from supervisor import launch,collect,READY


class SandboxTests(unittest.TestCase):
    def test_hash_and_handshake(self):
        data=b'abc'*1024
        r=collect(launch(),data)
        self.assertTrue(r.ready);self.assertEqual(r.status,'OK')
        self.assertEqual(r.data,hashlib.sha256(data).hexdigest().encode())

    def test_actual_denials(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'private-fixture';path.write_bytes(b'synthetic private test')
            r=collect(launch('probe'),os.fsencode(path))
            self.assertEqual(r.status,'OK')
            self.assertEqual(json.loads(r.data),dict(file_read=True,file_write=True,network=True,spawn=True,detach=True,signal_other=True))
            self.assertEqual(path.read_bytes(),b'synthetic private test')

    def test_memory_cap(self):
        self.assertEqual(collect(launch('allocate'),b'').data,b'LIMITED')

    def test_timeout_and_reaping(self):
        p=launch('hang');r=collect(p,b'',timeout=.35)
        self.assertTrue(r.ready);self.assertEqual(r.status,'TIMEOUT');self.assertEqual(p.returncode,-9)
        self.assertTrue(p.stdin.closed and p.stdout.closed)

    def test_output_cap(self):
        p=launch('flood');r=collect(p,b'',output_cap=512)
        self.assertEqual(r.status,'OUTPUT_LIMIT');self.assertEqual(r.data,b'');self.assertEqual(p.returncode,-9)

    def test_abnormal_exit(self):
        r=collect(launch('exit'),b'');self.assertEqual(r.status,'FAILED');self.assertEqual(r.returncode,7)

    def test_cpu_cap(self):
        # CPU and wall-clock caps independent. On a heavily throttled host the
        # wall cap may fire first; for this fixture require CPU-cap exit first.
        start=time.monotonic();r=collect(launch('hang'),b'',timeout=6)
        self.assertEqual(r.status,'FAILED');self.assertEqual(r.returncode,-9)
        self.assertLess(time.monotonic()-start,6)

    def test_parent_death(self):
        code='''import sys,time
sys.path.insert(0,sys.argv[1])
from supervisor import launch,READY
p=launch('hang'); assert p.stdout.read(len(READY))==READY
print(p.pid,flush=True); p.stdin.close(); time.sleep(10)
'''
        p=subprocess.Popen([sys.executable,'-c',code,str(Path(__file__).resolve().parent)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        fd=None
        try:
            self.assertTrue(select.select([p.stdout],[],[],3)[0]);pid=int(p.stdout.readline())
            fd=os.pidfd_open(pid);q=select.poll();q.register(fd,select.POLLIN)
            p.kill();p.wait(timeout=3)
            self.assertTrue(q.poll(750),'child remained live after supervisor died')
        finally:
            if fd is not None:
                # pidfd is tied to our own test child, never a guessed/reused PID.
                q=select.poll();q.register(fd,select.POLLIN)
                if not q.poll(0):signal.pidfd_send_signal(fd,signal.SIGKILL);q.poll(2000)
                os.close(fd)
            if p.poll() is None:p.kill();p.wait(timeout=3)
            p.stdout.close()

    def test_no_arbitrary_command(self):
        with self.assertRaises(ValueError):launch('/bin/sh')


class RuntimeProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'runtime.db'
        self.r=ProcessRuntime(self.path,'synthetic','owner','root','reviewer')
        self.addCleanup(self.r.close)

    def start(self,task='t',worker='w',scopes=('hash',),rounds=3,ttl=60,budget=8):
        e=self.r.dispatch('root',task,worker,list(scopes),rounds=rounds,ttl=ttl,budget=budget)
        return self.r.claim(worker,task,e)

    def test_complete_recall_and_auto_next(self):
        l=self.start(scopes=('hash','recall'),rounds=2)
        self.r.graph.put('w','m',expected=0,domain='math',summary='synthetic invariant',status='hypothesis',features=['invariant'],locator='fixture:m',source=b'test')
        r=self.r.execute('w','t',l,'mem','recall','invariant');self.assertEqual(len(r['result']['items']),1)
        r=self.r.execute('w','t',l,'one','hash','alpha');self.assertEqual(r['status'],'SUCCEEDED')
        self.r.review('reviewer','t',l,r['ref'],passed=True)
        e=self.r.complete('root','t',l,r['ref']);self.assertIsNotNone(e)
        l=self.r.claim('w','t',e);r=self.r.execute('w','t',l,'two','hash','beta')
        self.r.review('reviewer','t',l,r['ref'],passed=True)
        self.assertIsNone(self.r.complete('root','t',l,r['ref'],finished=True));self.assertTrue(self.r.verify())
        self.assertEqual(self.r.ready('root'),[])

    def test_duplicate_24_real_admissions(self):
        l=self.start(budget=1)
        with ThreadPoolExecutor(max_workers=8) as ex:
            rows=list(ex.map(lambda _:self.r.execute('w','t',l,'same','hash','data'),range(24)))
        self.assertEqual(sum(not x['replayed'] for x in rows),1)
        self.assertEqual(self.r.snapshot('root')['task:t']['used'],1)
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'same','hash','different')
        self.assertTrue(self.r.verify())

    def test_two_real_children_and_capacity(self):
        ls=[self.start('t'+str(i),'w'+str(i)) for i in range(3)]
        barrier=threading.Barrier(3);release=threading.Event()
        def held_collect(p,*a,**kw):
            barrier.wait(timeout=3);release.wait(timeout=3);return collect(p,*a,**kw)
        with patch('process_runtime.collect',held_collect),ThreadPoolExecutor(max_workers=2) as ex:
            fs=[ex.submit(self.r.execute,'w'+str(i),'t'+str(i),ls[i],'job','hash','data'+str(i)) for i in range(2)]
            try:
                barrier.wait(timeout=3)
                ps=[p for _,p in self.r._active.values()]
                self.assertEqual(len(ps),2);self.assertEqual(len({p.pid for p in ps}),2)
                self.assertTrue(all(p.poll() is None for p in ps))
                with self.assertRaises(GateDenied):self.r.execute('w2','t2',ls[2],'job','hash','data2')
            finally:release.set()
            self.assertTrue(all(f.result(timeout=6)['status']=='SUCCEEDED' for f in fs))
        self.assertEqual(self.r.snapshot('root')['task:t2']['used'],0)
        self.assertEqual(len(self.r._active),0)

    def test_real_global_stop_reap_restart(self):
        l=self.start();v=self.start('b','v');entered=threading.Barrier(3)
        def held(p,*a,**kw):entered.wait(timeout=3);return collect(p,*a,**kw)
        with patch.object(self.r,'_spawn',lambda:launch('hang')),patch('process_runtime.collect',held),ThreadPoolExecutor(max_workers=2) as ex:
            fs=[ex.submit(self.r.execute,w,t,ll,'job','hash','test') for w,t,ll in [('w','t',l),('v','b',v)]]
            entered.wait(timeout=3);ps=[p for _,p in self.r._active.values()]
            now=time.monotonic();st=self.r.interrupt('owner','EMERGENCY_STOP');latency=time.monotonic()-now
            self.assertTrue(st['quiescent']);self.assertEqual(st['stopped'],2)
            self.assertTrue(all(p.poll()==-9 for p in ps));self.assertLess(latency,3)
            self.assertTrue(all(f.result(timeout=5)['status']=='CANCELLED' for f in fs))
        self.assertEqual(self.r.ready('root'),[])
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'late','hash','late')
        self.assertFalse(any(k.startswith('op:') for k in self.r.snapshot('root')))
        tip=self.r.tip('owner');self.r.close()
        with ProcessRuntime(self.path,'synthetic','owner','root','reviewer',tip) as reopened:
            self.assertEqual(reopened.ready('root'),[])
            with self.assertRaises(GateDenied):reopened.resume('root')
            self.assertIn('t',reopened.resume('owner'))
            self.assertTrue(reopened.verify())

    def test_branch_stop_does_not_stop_sibling(self):
        l=self.start();v=self.start('b','v');entered=threading.Barrier(2)
        def held(p,*a,**kw):entered.wait(timeout=3);return collect(p,*a,**kw)
        with patch.object(self.r,'_spawn',lambda:launch('hang')),patch('process_runtime.collect',held),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.execute,'w','t',l,'job','hash','test');entered.wait(timeout=3)
            self.assertTrue(self.r.interrupt('owner','STOP','t')['quiescent'])
            self.assertEqual(f.result(timeout=5)['status'],'CANCELLED')
        self.assertEqual(self.r.execute('v','b',v,'job','hash','sibling')['status'],'SUCCEEDED')

    def test_scope_and_identity_before_spawn(self):
        l=self.start(scopes=('recall',))
        with patch.object(self.r,'_spawn',side_effect=AssertionError('unauthorized spawn')):
            with self.assertRaises(GateDenied):self.r.execute('w','t',l,'job','hash','test')
            with self.assertRaises(GateDenied):self.r.execute('other','t',l,'job','hash','test')
            with self.assertRaises(GateDenied):self.r.execute('w','t',l,'job','exec','test')
        self.assertEqual(self.r.snapshot('root')['task:t']['used'],0)

    def test_failed_process_cannot_be_reviewed_or_auto_continue(self):
        l=self.start()
        with patch.object(self.r,'_spawn',lambda:launch('exit')):
            r=self.r.execute('w','t',l,'fail','hash','x')
        self.assertEqual(r['status'],'FAILED')
        self.assertEqual(self.r.snapshot('root')['task:t']['status'],'BLOCKED')
        self.assertEqual(self.r.ready('root'),[])
        with self.assertRaises(GateDenied):self.r.review('reviewer','t',l,r['ref'],passed=True)

    def test_actual_crash_durable_uncertain_and_explicit_reconcile(self):
        self.r.close()
        # Crash a trusted synthetic host after it has registered an actual child.
        code='''import sys,os
sys.path.insert(0,sys.argv[1])
from process_runtime import ProcessRuntime
from supervisor import launch,READY
import process_runtime
r=ProcessRuntime(sys.argv[2],'synthetic','owner','root','reviewer')
e=r.dispatch('root','t','w',['hash']);l=r.claim('w','t',e)
r._spawn=lambda:launch('hang')
def die(p,*args,**kw):
 assert p.stdout.read(len(READY))==READY
 os._exit(87)
process_runtime.collect=die
r.execute('w','t',l,'job','hash','synthetic')
'''
        x=subprocess.run([sys.executable,'-c',code,str(Path(__file__).resolve().parent),str(self.path)],capture_output=True,timeout=5)
        self.assertEqual(x.returncode,87,x.stderr)
        with ProcessRuntime(self.path,'synthetic','owner','root','reviewer') as reopened:
            self.assertEqual(reopened.snapshot('root')['root']['intent'],'STOP')
            self.assertFalse(reopened.interrupt('owner','STOP')['quiescent'])
            with self.assertRaises(GateDenied):reopened.resume('owner')
            reopened.resolve_uncertain('owner','t','job',note='synthetic test owner reconciled; no external effects allowed')
            self.assertIn('t',reopened.resume('owner'));self.assertTrue(reopened.verify())

    def test_late_success_before_commit_is_discarded(self):
        l=self.start();finished=threading.Event();release=threading.Event()
        def held(p,*args,**kw):
            out=collect(p,*args,**kw)
            if out.status=='OK':finished.set()
            release.wait(timeout=3);return out
        with patch('process_runtime.collect',held),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.execute,'w','t',l,'late','hash','valid-but-late')
            try:
                self.assertTrue(finished.wait(3));self.assertTrue(self.r.interrupt('owner','STOP')['quiescent'])
            finally:release.set()
            self.assertEqual(f.result(timeout=5)['status'],'CANCELLED')
        self.assertFalse(any(k.startswith('op:') for k in self.r.snapshot('root')))
        self.assertTrue(self.r.verify())

    def test_twenty_processes_reaped_no_fd_growth(self):
        l=self.start(budget=24);before=len(os.listdir('/proc/self/fd'))
        for i in range(20):
            result=self.r.execute('w','t',l,'id'+str(i),'hash','fixture'+str(i))
            self.assertEqual(result['status'],'SUCCEEDED')
        self.assertEqual(self.r._active,{})
        self.assertEqual(len(os.listdir('/proc/self/fd')),before)
        self.assertTrue(self.r.verify())

    def test_close_cannot_release_host_lock_while_collector_active(self):
        l=self.start();entered=threading.Event();release=threading.Event()
        def held(p,*args,**kw):
            entered.set();release.wait(timeout=3);return collect(p,*args,**kw)
        with patch('process_runtime.collect',held),ThreadPoolExecutor(max_workers=1) as ex:
            f=ex.submit(self.r.execute,'w','t',l,'job','hash','fixture')
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(RuntimeError):self.r.close()
                with self.assertRaises(BlockingIOError):ProcessRuntime(self.path,'synthetic','owner','root','reviewer')
            finally:release.set()
            self.assertEqual(f.result(timeout=5)['status'],'CANCELLED')

    def test_single_trusted_host_lock(self):
        with self.assertRaises(BlockingIOError):ProcessRuntime(self.path,'synthetic','owner','root','reviewer')

    def test_no_cross_operation_id_reuse(self):
        l=self.start(scopes=('hash','recall'))
        self.r.execute('w','t',l,'same','hash','payload')
        with self.assertRaises(GateDenied):self.r.execute('w','t',l,'same','recall','payload')


if __name__=='__main__':unittest.main()
