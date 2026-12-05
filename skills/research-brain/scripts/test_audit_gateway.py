import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from audit_gateway import AuditGateway


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, 'test.sqlite')
        self.g = AuditGateway(self.path, 'instance-1', 'root')

    def dispatch(self, task='t1', worker='w1', budget=2):
        return self.g.dispatch('root', task, worker, ['read'], ttl=60, budget=budget)

    def admit(self, worker='w1', task='t1', operation='read', goal=1, contract=1):
        return self.g.admit(worker, task, operation, goal=goal, contract=contract)

    def test_scope_and_identity(self):
        self.dispatch()
        self.assertTrue(self.admit()['allowed'])
        self.assertEqual(self.admit(operation='write')['reason'], 'scope')
        self.assertEqual(self.admit(worker='w2')['reason'], 'identity')
        self.assertTrue(self.g.verify())

    def test_dispatch_authority_and_duplicate(self):
        self.assertFalse(self.g.dispatch('w1', 't1', 'w1', ['read'], ttl=60, budget=2)['allowed'])
        self.assertTrue(self.dispatch()['allowed'])
        self.assertEqual(self.dispatch()['reason'], 'duplicate_task')

    def test_goal_stale_and_root_only(self):
        self.dispatch()
        self.assertFalse(self.g.advance_goal('w1', expected_goal=1)['allowed'])
        self.assertTrue(self.g.advance_goal('root', expected_goal=1)['allowed'])
        self.assertEqual(self.admit()['reason'], 'stale')
        self.assertFalse(self.g.advance_goal('root', expected_goal=1)['allowed'])

    def test_contract_stale(self):
        self.dispatch()
        self.assertEqual(self.admit(contract=2)['reason'], 'stale')

    def test_revocation(self):
        self.dispatch()
        self.assertFalse(self.g.revoke('w1', 't1')['allowed'])
        self.assertTrue(self.g.revoke('root', 't1')['allowed'])
        self.assertEqual(self.admit()['reason'], 'revoked')

    def test_lease_expiry(self):
        with patch('audit_gateway.time.time', return_value=100): self.dispatch()
        with patch('audit_gateway.time.time', return_value=160): self.assertEqual(self.admit()['reason'], 'expired')

    def test_concurrent_budget_and_sequence(self):
        self.dispatch(budget=5)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.admit(), range(24)))
        self.assertEqual(sum(r['allowed'] for r in results), 5)
        self.assertEqual(sorted(r['seq'] for r in results), list(range(2, 26)))
        self.assertTrue(self.g.verify())

    def test_parallel_branches_and_restart(self):
        self.dispatch(); self.dispatch('t2', 'w2')
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = list(pool.map(lambda p: self.admit(*p), [('w1', 't1'), ('w2', 't2')]))
        self.assertTrue(a['allowed'] and b['allowed'])
        tip = max((a, b), key=lambda r: r['seq'])
        restarted = AuditGateway(self.path, 'instance-1', 'root')
        self.assertTrue(restarted.verify((tip['seq'], tip['hash'])))
        with self.assertRaises(ValueError): AuditGateway(self.path, 'instance-2', 'root')

    def test_denials_are_audited(self):
        self.dispatch(); r = self.admit(operation='write')
        self.assertEqual(r['seq'], 2)
        self.assertTrue(self.g.verify((r['seq'], r['hash'])))

    def test_tampering_and_missing_tail(self):
        self.dispatch(); r = self.admit()
        checkpoint = (r['seq'], r['hash'])
        with sqlite3.connect(self.path) as db: db.execute('DELETE FROM events WHERE seq=2')
        self.assertFalse(self.g.verify(checkpoint))
        with sqlite3.connect(self.path) as db: db.execute("UPDATE events SET body='{}'")
        self.assertFalse(self.g.verify())


if __name__ == '__main__': unittest.main()
