# Research Brain acceptance — 2026-12-05

**Verdict: component checks PASS; production integration HOLD.**
This is a generic engineering receipt, not a release or an assertion of autonomous scientific capability. No private project data is included.

## Frozen baseline and observed execution

Frozen commit: `1676b706d8ad7a4dcf8ba6df7f0d1c4362fa6ad7`. All six script/test blobs were matched against their Git blob SHA identities, then executed locally in a disposable directory: 31/31 unit tests passed (10 branch gate, 10 audit gateway, 11 meaning graph). These are separate reference components, not an integrated runtime.

Eight additional synthetic probes reproduced the following gaps:
1. Identical admission requests consume two quota slots; execution-level idempotency is absent.
2. Direct modification of the synthetic task-state table does not invalidate the event-chain verification. This assumes direct database access, not a sandbox escape.
3. Revoking one task does not prohibit dispatch of another; a global human-stop latch is absent from the frozen gateway.
4. An approved scope at contract revision 2 is rejected as stale by the separate audit gateway. Safe denial, but missing shared contract transaction.
5. When two accepted edges connect the same nodes, an analogy can hide a later contradiction without setting the omission indicator.
6. When both endpoints are direct retrieval hits, relation context and counterexamples can be omitted.
7. The recall API requires explicit normalized ASCII tags; a natural-language event adapter is absent.
8. A nonempty unresolved evidence reference can receive workflow acceptance from the trusted reviewer/controller roles. Actual evidence resolution and verification remain required; workflow status is not scientific proof.

## Independent feasibility experiments

A separate disposable SQLite event-loop reference (not merged into the frozen implementation) passed 13 synthetic tests: completion-driven continuation, concurrent deduplication, persisted stop across restart, stale result rejection, 40 stop/completion races, explicit resume with new epoch, branch/global precedence, uncertain-effect blocking, finite rounds, repeated result blocking, failed verification, transactional rollback, and deadline/role checks. Actor identity and checkpoint verification were trusted test inputs. This is not a deployed scheduler, authentication system, or evidence validator.

A controlled Linux supervisor experiment terminated and reaped two known parent processes and two descendants after they ignored SIGTERM. Observed elapsed time was about 162 ms, including the 150 ms grace period. It does not establish a production latency guarantee, arbitrary process containment, or reversal of external side effects. A namespace sandbox probe requiring an independent /proc mount was denied by the environment; no isolation claim is made.

## Release gates

- Unify durable human-priority stop, execution admission, contract revision, result commits and event outbox; bind operations to unique request IDs, leases and epochs. Verify actual quiescence separately from desired stop state.
- Separate node and edge deduplication; preserve contradictions, conditions and explicit omissions. Resolve and verify evidence references before promotion.
- Implement bounded multilingual task-event retrieval and candidate association, without relaxing protected goals.
- Integrate authenticated execution and real sandbox enforcement, resource limits and cleanup.
- Run the previously specified matched real-workflow pilot only after prerequisites pass, with independent scoring and no private content in this repository.

The frozen component code and main branch have not been changed by this receipt. This record does not establish whole-system acceptance.
