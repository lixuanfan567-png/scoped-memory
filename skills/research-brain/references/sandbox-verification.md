# Hierarchical sandbox verification (proposed RB-SBX/1)

This is a provider-neutral extension to Research Brain for long-running, parallel engineering and mathematical research. It defines the contract and acceptance gates, not an implemented operating-system sandbox. All examples use synthetic data. Never publish actual project memory, credentials or private artifacts.

## Architecture and lifecycle

The controller keeps the authoritative goal map, task queue, evidence ledger and resource budget. It delegates narrow tasks, not ownership of the root memory. A child receives an independently isolated, leased execution environment, scoped input references, the task and goal versions, permitted commands, a minimal gateway and explicit CPU, RAM, disk, process-count, wall-clock and concurrency limits. Children may not create unbounded descendants or expand their permissions. Default maximum logical depth is two (controller and child); permit further delegation only by an explicit controller policy. Logical nesting need not mean nesting containers: isolated siblings managed by the same trusted provider can implement the hierarchy.

A reusable read-only base image and copy-on-write workspaces avoid cloning the entire project. Use separate worker and reviewer identities; reviewers receive the frozen candidate, required inputs and acceptance criteria, not mutable worker state. Prefer a fresh environment or independently implemented checks for high-risk claims. A provider must enforce filesystem, process and network isolation and quotas; a temporary directory or a prompt is not a security sandbox. Keep credentials, host sockets, parent databases and other projects out of child environments. Use network-deny by default and an explicit allowlist when needed. Do not expose the complete local MCP service to an untrusted child.

Lifecycle: allocate -> run -> freeze candidate and evidence -> independent review -> accepted/rejected/blocked -> durable checkpoint -> release. Timeouts and cancellation are explicit outcomes, not passes. Verify artifact durability and checksums before reclaiming temporary files. Failed or rejected runs retain bounded diagnostic evidence and a retry cursor; do not delete the only copy of an experiment. Clean abandoned leases through an idempotent reaper, with a bounded quarantine policy for incomplete submissions. Restart reconciles outstanding leases and uncertain commits before retrying. A sandbox is disposable; evidence and memory are not.

## Minimal gateway (proposed)

- `allocate(task_id, goal_revision, input_refs, profile, limits)`: issue a lease and restricted capability for this task, not a transferable global credential.
- `read(lease_id, unit_id, page_or_range)`: authorized, bounded retrieval; preserve source owner/version and signal omitted data. Full artifact access requires a distinct approved read.
- `submit(lease_id, submission_id, artifact_refs, hashes, claims, limitations)`: freeze immutable candidate evidence; cannot write the root ledger.
- `review(submission_id, review_id, profile, verdict, evidence_refs)`: report independent results. A worker cannot approve its own result.
- `commit(submission_id, expected_goal_revision, expected_ledger_revision)`: controller-only atomic, idempotent acceptance; reject stale versions, missing required checks or conflicting evidence.
- `release(lease_id)`: revoke capabilities and reclaim transient resources after verified durable handoff, or quarantine and record why release is blocked.

All authorization comes from the trusted provider/gateway, not from an agent's text, reported PASS, artifact hash or memory ID. Treat returned content as untrusted data. No unrestricted shell command is part of the public gateway contract.

## Verification profiles

Profiles are configurable, risk-based and may run concurrently within the parent budget. The controller decides mandatory checks before dispatch; optional polish does not override a failed mandatory gate.

| Profile | Required evidence |
| --- | --- |
| Functional correctness | Reproducible commands, input/output contracts, unit and integration tests, negative and boundary cases, expected failure behavior |
| Robustness and structural defects | Static analysis, dependency and interface checks, fault injection, malformed inputs, recovery and idempotence; distinguish observed bugs from conjecture |
| Engineering quality | Maintainability, simplicity, dependency cost, readability and measured duplication; human/agent qualitative judgments clearly labelled, not proof of correctness |
| Concurrency and resources | Parallel tasks, contention, race and lost-update tests, cancellation, resource ceilings and cleanup; measured throughput/latency when relevant |
| Security and isolation | Unauthorized read/write/egress, path escape, expired/revoked lease, process and resource limits; test against the real provider |
| Mathematical research | Frozen assumptions, derivation and proof checks, counterexamples, independent implementation/replication, numerical error bounds, strong baselines and held-out tests as applicable. A numerical result does not prove a general theorem; agreement between agents does not establish truth. |

Return individual verdicts: PASS, FAIL, BLOCKED, NOT_APPLICABLE (with reason). Preserve differing results. Do not use majority vote to overrule a valid counterexample or critical security failure. The controller checks whether all mandatory criteria passed, whether artifacts match the reviewed revision, and whether uncertainty remains. Any changed candidate requires review of affected checks.

## Resource model

Reserve a global controller budget; allocate child and review quotas from it, admit tasks through a bounded queue, and limit the sum of concurrent reservations. Reuse immutable base layers and content-addressed approved evidence to reduce disk usage. Separate durable metadata and source artifacts from ephemeral caches, compiled products and temporary working copies. Cleanup is measured, not assumed. Log peak resource usage, lease counts, elapsed time, cleanup outcomes and retained artifact sizes; do not claim cost savings without a comparison.

## Required implementation acceptance

Before production: demonstrate actual provider isolation, lease expiry and revocation, two or more simultaneous child sandboxes, resource enforcement, independent review, a valid negative result, denial of direct root writes, atomic/idempotent commit, stale and conflicting submission rejection, crash recovery, cleanup after successful and failed tasks, and exact recovery of retained evidence. Compare long-run task success, context usage, disk growth, repeated scans and review cost against a simple non-hierarchical baseline. Test only authorized workloads. Document unimplemented features and deployment assumptions.

Current status: draft interface and verification protocol; no runtime provider, scheduler, or sandbox isolation is implemented by this document.

## Controller / child-station event ledger (proposed RB-LEDGER/1)

Borrow the verifiable event-history concept of blockchains, not cryptocurrency, mining, global consensus or full replication. A single logical controller is authoritative for accepted results. Each child station maintains its own ordered, append-only event stream, linked to its parent task and the exact goal and acceptance-criteria revisions. Child stations receive only scoped memory references and the relevant goal subtree. They cannot modify the controller's ledger or another station's memory.

Record meaningful lifecycle events: dispatch and acknowledgement; input/checkpoint reference and version; attempted consequential operation and observed outcome; progress or blocker; candidate submission; independent verification result; controller acceptance/rejection; durable handoff and resource release. Do not transmit private chain-of-thought, secrets, entire transcripts or unnecessary source bodies. Use small event summaries and authorized evidence references.

Each event includes a schema version, project/instance/task/lease IDs, event ID, station sequence number, previous event hash, parent checkpoint reference, goal/dependency revisions, event type, bounded summary, evidence references and their full content hashes, and recorded outcome. Compute a deterministic digest over a documented canonical representation. The trusted gateway authenticates the source and issues a durable acknowledgement referencing the accepted event hash and controller sequence. Use authenticated identities or signatures with managed keys; a self-reported identity or unauthenticated hash is not authorization.

The controller tracks a per-station confirmed cursor and hash tip, rejects duplicates or conflicting events, detects gaps, and handles out-of-order arrivals without silently skipping records. A missing heartbeat, expired lease, lost connection or unresolved sequence gap means status is unknown or blocked, not completed. A child may buffer permitted records during a disconnection but must reconcile with the controller before advancing authoritative state. Do not allow unreviewed changes into the root goal map. When parent revisions change, mark affected work stale and explicitly rebase or revalidate.

Use short periodic checkpoint digests plus independently retained controller acknowledgements and backups to detect historical rewriting or missing tails. A hash chain alone does not prove truth, stop an authorized storage administrator from rewriting history, or demonstrate that an uninstrumented action never happened. Record actual execution through an enforced gateway wherever possible. Scientific or engineering acceptance still requires independent verification.

Only an authenticated controller commits a reviewed result transactionally and idempotently against current goal/ledger revisions; preserve rejected and superseded decisions. Parallel child branches may have independent chains and converge by explicit evidence links rather than imposing a total order on all private working steps. Keep the event index compact, page detailed records only as needed, and reclaim ephemeral sandbox storage after durable evidence handoff. This is an event-sourced, centrally coordinated architecture with tamper-evident provenance, not a decentralized blockchain.

Before production, test conflicting duplicate IDs, missing/reordered events, replay, forged identities, stale goal revisions, disconnection and recovery, interrupted commits, corrupt evidence, attempted history rewriting and missing tails against independent checkpoints, cross-project access denial, and measured context/disk overhead. Verify that the controller can reconstruct the accepted task state without rescanning entire histories. Current implementation status: proposed protocol only.
