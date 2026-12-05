import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from meaning_graph import MeaningGraph, packed


class MeaningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'graph.sqlite')
        self.g = MeaningGraph(self.path,'demo-instance','root','reviewer')
        self.a = self.put('worker','a','math','invariant')
        self.b = self.put('worker','b','physics','symmetry')
        self.c = self.put('worker','c','biology','adaptation')
        self.d = self.put('worker','d','engineering','state-machine')
        for reader in ('root','reviewer'): self.g.grant('worker',reader)

    def put(self, owner, uid, domain, tag, expected=0):
        return self.g.put(owner,uid,expected=expected,domain=domain,summary='Synthetic proposition '+uid,
                          status='hypothesis',features=[tag],locator='fixture:'+uid,source=('source '+uid).encode())

    def propose(self, refs=None, rid='r'):
        self.g.propose('worker',rid,refs or [self.a,self.b,self.c,self.d],kind='analogy',
                       rationale='Compare synthetic structures',conditions='Not formal equivalence',evidence='fixture:review')

    def approve(self, rid='r'):
        self.g.review('reviewer','worker',rid,passed=True,note='synthetic review')
        self.g.accept('root','worker',rid)

    def recall(self, actor='worker', **kw): return self.g.recall(actor,['invariant'],**kw)

    def test_cross_domain_vs_direct(self):
        self.propose(); self.approve()
        self.assertEqual(len(self.recall(depth=0)['items']),1)
        items = self.recall(budget=4096)['items']
        self.assertEqual({i['domain'] for i in items},{'math','physics','biology','engineering'})
        self.assertEqual(items[1]['why']['relation'][2],'analogy')
        self.assertEqual(items[1]['why']['conditions'],'Not formal equivalence')

    def test_candidate_and_rejected_not_recalled(self):
        self.propose(); self.assertEqual(len(self.recall()['items']),1)
        self.g.review('reviewer','worker','r',passed=False,note='misleading analogy')
        with self.assertRaises(ValueError): self.g.accept('root','worker','r')
        self.assertEqual(len(self.recall()['items']),1)

    def test_independent_review_and_controller_gate(self):
        self.propose()
        with self.assertRaises(PermissionError): self.g.review('worker','worker','r',passed=True,note='self')
        with self.assertRaises(ValueError): self.g.accept('root','worker','r')
        self.g.review('reviewer','worker','r',passed=True,note='review')
        with self.assertRaises(PermissionError): self.g.accept('worker','worker','r')
        self.assertEqual(len(self.recall()['items']),1)
        self.g.accept('root','worker','r')
        self.assertGreater(len(self.recall()['items']),1)

    def test_exact_source_and_separate_grant(self):
        self.assertEqual(self.g.read_source('worker',self.a),b'source a')
        with self.assertRaises(PermissionError): self.g.read_source('root',self.a)
        self.g.grant('worker','root',source=True)
        self.assertEqual(self.g.read_source('root',self.a),b'source a')
        self.g.revoke('worker','root')
        with self.assertRaises(PermissionError): self.g.read_source('root',self.a)
        self.assertEqual(self.recall('root')['items'],[])

    def test_source_tampering_detected(self):
        with sqlite3.connect(self.path) as db: db.execute("UPDATE units SET source=? WHERE id='a'",(b'changed',))
        with self.assertRaises(ValueError): self.g.read_source('worker',self.a)

    def test_private_endpoint_not_leaked(self):
        secret = self.put('other','secret','private','invariant')
        baseline = self.recall()
        with self.assertRaises(PermissionError): self.propose([self.a,secret])
        self.g.grant('other','worker')
        self.propose([self.a,secret])
        with self.assertRaises(ValueError): self.approve()
        for reader in ('root','reviewer'): self.g.grant('other',reader)
        self.approve()
        self.assertTrue(any(i['ref'][0]=='other' for i in self.recall()['items']))
        self.g.revoke('other','worker')
        self.assertEqual(self.recall(),baseline)

    def test_revision_invalidates_links_preserves_original(self):
        self.propose(); self.approve()
        new = self.put('worker','b','physics','symmetry',expected=1)
        self.assertEqual(new[-1],2)
        self.assertEqual(len(self.recall()['items']),1)
        self.assertEqual(self.g.read_source('worker',self.b),b'source b')
        with self.assertRaises(ValueError): self.put('worker','b','physics','symmetry',expected=1)

    def test_budget_and_restart(self):
        self.propose(); self.approve()
        for budget in (128,512,1024,2048,4096):
            packet = self.recall(budget=budget)
            self.assertLessEqual(len(packed(packet)),budget)
        self.assertTrue(self.recall(budget=128)['more'])
        restarted = MeaningGraph(self.path,'demo-instance','root','reviewer')
        self.assertEqual(restarted.recall('worker',['invariant']),self.recall())
        with self.assertRaises(ValueError): MeaningGraph(self.path,'other-instance','root','reviewer')

    def test_depth_and_fanout(self):
        e = self.put('worker','e','chemistry','bond')
        self.propose([self.a,self.b],'r1'); self.approve('r1')
        self.propose([self.b,e],'r2'); self.approve('r2')
        self.assertNotIn('chemistry',{i['domain'] for i in self.recall(depth=1,budget=4096)['items']})
        self.assertIn('chemistry',{i['domain'] for i in self.recall(depth=2,budget=4096)['items']})
        self.propose([self.a,self.c],'r3'); self.approve('r3')
        self.assertTrue(self.recall(fanout=1,budget=4096)['more'])

    def test_concurrent_revision(self):
        def write(_):
            try: self.put('worker','a','math','invariant',expected=1); return True
            except ValueError: return False
        with ThreadPoolExecutor(max_workers=8) as pool: results=list(pool.map(write,range(24)))
        self.assertEqual(sum(results),1)
        self.assertEqual(self.recall()['items'][0]['ref'][-1],2)

    def test_input_bounds_and_duplicate_endpoints(self):
        with self.assertRaises(ValueError): self.recall(depth=3)
        with self.assertRaises(ValueError): self.recall(budget=127)
        with self.assertRaises(ValueError): self.propose([self.a,self.a])


if __name__=='__main__': unittest.main()
