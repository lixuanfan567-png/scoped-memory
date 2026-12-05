import unittest
from copy import deepcopy
from branch_gate import apply, check_scope, GateDenied


class TestGate(unittest.TestCase):
    def setUp(self):
        self.s = dict(controller="root", worker="child", revision=0,
                      goal_revision=1, contract_revision=1,
                      approved_scopes=["assigned"], proposals={})
        self.p = dict(kind="discover", proposal_id="p1", goal_revision=1,
                      problem="new issue", evidence_ref="synthetic-evidence-1",
                      impact="may affect goal", requested_scope="new-scope")
        self.d = dict(kind="decide", proposal_id="p1", decision="APPROVE",
                      reason="reviewed", approved_scope="new-scope")

    def submit(self):
        return apply(self.s, "child", self.p, expected_revision=0)

    def check(self, s, scope, rev=1, goal=1):
        return check_scope(s, "child", scope, contract_revision=rev, goal_revision=goal)

    def test_discovery_does_not_authorize(self):
        s = self.submit()
        self.assertEqual(s["proposals"]["p1"]["status"], "PENDING")
        self.assertTrue(self.check(s, "assigned"))
        with self.assertRaises(GateDenied): self.check(s, "new-scope")
        self.assertEqual(self.s["proposals"], {})

    def test_controller_approval(self):
        s = apply(self.submit(), "root", self.d, expected_revision=1)
        self.assertTrue(self.check(s, "new-scope", 2))
        with self.assertRaises(GateDenied): self.check(s, "new-scope", 1)

    def test_worker_cannot_self_approve(self):
        s = self.submit()
        with self.assertRaises(GateDenied): apply(s, "child", self.d, expected_revision=1)

    def test_rejection_retains_evidence(self):
        s = apply(self.submit(), "root", dict(self.d, decision="REJECT"), expected_revision=1)
        self.assertEqual(s["proposals"]["p1"]["evidence_ref"], "synthetic-evidence-1")
        with self.assertRaises(GateDenied): self.check(s, "new-scope")

    def test_duplicate_and_stale(self):
        s = self.submit()
        with self.assertRaises(GateDenied): apply(s, "child", self.p, expected_revision=1)
        with self.assertRaises(GateDenied): apply(s, "root", self.d, expected_revision=0)

    def test_goal_revision_change(self):
        s = self.submit(); s["goal_revision"] = 2
        with self.assertRaises(GateDenied): apply(s, "root", self.d, expected_revision=1)
        with self.assertRaises(GateDenied): self.check(s, "assigned")

    def test_modified_scope_needs_new_proposal(self):
        with self.assertRaises(GateDenied):
            apply(self.submit(), "root", dict(self.d, approved_scope="other"), expected_revision=1)

    def test_defer_and_resume(self):
        s = apply(self.submit(), "root", dict(self.d, decision="DEFER"), expected_revision=1)
        with self.assertRaises(GateDenied): self.check(s, "new-scope")
        s = apply(s, "root", dict(kind="resume_deferred", proposal_id="p1"), expected_revision=2)
        s = apply(s, "root", self.d, expected_revision=3)
        self.assertTrue(self.check(s, "new-scope", 2))

    def test_missing_evidence_and_wrong_actor(self):
        with self.assertRaises(GateDenied): apply(self.s, "child", dict(self.p, evidence_ref=""), expected_revision=0)
        with self.assertRaises(GateDenied): apply(self.s, "other", self.p, expected_revision=0)

    def test_replay_decision_and_input_integrity(self):
        s = self.submit(); old = deepcopy(s)
        approved = apply(s, "root", self.d, expected_revision=1)
        self.assertEqual(s, old)
        with self.assertRaises(GateDenied): apply(approved, "root", self.d, expected_revision=2)


if __name__ == "__main__":
    unittest.main()
