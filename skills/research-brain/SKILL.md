---
name: research-brain
description: Coordinate long-running complex work with a protected goal map, compact scoped memory, evidence-led checkpoints, and separately owned worker branches.
---

# Research Brain (draft protocol)

A model-independent coordination skill for long-running research and software development. Use Scoped Memory for durable, bounded local recall. Keep the controller and worker tasks separate. This document specifies a workflow, not an implemented multi-agent scheduler or authorization mechanism.

## Three layers

1. **Runtime**: one logical gateway for authenticated reads and writes, project/task ownership, bounded retrieval, dispatch, result verification, and checkpointing.
2. **Parameters**: stable project and instance IDs, versioned goal map, task dependencies, priorities, acceptance criteria, cursors and provenance links.
3. **Source data**: exact source artifacts remain in an approved private workspace. The memory index holds short factual summaries, artifact identifiers, hashes and version links. Read approved original bytes only when needed. Never publish source data or store secrets, credentials, personal data or full transcripts in the public repository.

The root goal and owner-approved corrections are protected by explicit authorization and version checks, not simply by high numerical importance. A new scientific hypothesis or an implementation detail must not replace the root goal. Scientific validity, engineering tests and artifact integrity are separate verdicts.

## Controller and worker branches

- The controller owns the authoritative goal map and accepted evidence ledger. Each independent worker has its own task ID, owner, local checkpoint and evidence records. Sharing is explicit and read-only by default.
- Dispatch a narrow objective with the goal version, relevant prior memory IDs, dependency versions, prohibited actions, acceptance criteria and a bounded context budget. Grant only the permissions necessary for the task, through an actual local authorization mechanism.
- Workers must recover relevant existing memory before scanning historical data. Reuse a saved cursor and source fingerprints. Scan only new or unaccounted-for records, record unresolved sources, and never report a repeated artifact as new evidence.
- Workers can return proposed results and evidence references, but cannot rewrite the parent goal, another worker's memory or the accepted ledger. A reference retains its original owner and version.
- A reviewer checks scope, source and version, reproducibility, evidence hashes, conflicts and acceptance criteria. Do not mistake a matching hash, a worker's reported PASS or a test of the memory engine for proof of a scientific claim.
- Only the controller commits a reviewed result to the authoritative ledger. Commit once using the submission ID and a current expected goal/ledger revision. Reject stale writes and duplicate submissions. Preserve failed and rejected attempts, with reasons and a next step; do not discard inconvenient negative results.
- If a dependency changed, mark the dependent task stale and re-evaluate only affected nodes. On interruption, restore the last durable checkpoint and reconcile uncertain commits before retrying. A timeout is not success or cancellation.

## Compact records (proposed RB/1)

Task: `task_id, owner_id, parent_id, goal_version, node_id, dependency_versions, acceptance, status, next_step`.

Memory: `unit_id, owner_id, topic, summary, evidence_level, status, blocker, next_step, source_ref, source_hash, links, supersedes`.

Submission: `submission_id, task_id, goal_version, expected_ledger_revision, result_summary, evidence_refs, test_results, limitations`.

Review: `submission_id, reviewer_id, verdict, evidence_checks, reasons, reviewed_revision`.

Use stable identifiers. Keep source and derived interpretation distinct. Return a bounded map first, then category summaries, then exact record IDs. Page large results with stable cursors; never silently truncate the root goal or a critical acceptance condition. Full artifact access requires a separate authorized read.

## Integration with existing Scoped Memory

Use `memory_init_project`, `memory_open_task`, `memory_task_context`, `memory_recall_compact`, `memory_task_checkpoint` and `memory_close_task` as documented in the existing skill. For engineering work use EIR/1. Only use existing cross-project inheritance grants with explicit source project IDs. These tools do not create worker processes or grant access to underlying files. Do not claim automatic dispatch, verified reviews, atomic parent commits, or enforcement of the proposed RB/1 protocol unless an integration implements and tests those operations.

## Required acceptance before production

Test independent workers, read-only cross-owner references, unauthorized writes, duplicate and concurrent submissions, stale dependencies, forged evidence, partial reads, interruptions and restart, revocation, bounded context, and reconciliation of incomplete commits. Compare a long-running real workflow against a baseline: repeated scans, goal drift, recovery accuracy, context cost, evidence omissions and time to useful results. Use synthetic public fixtures; keep real project data private.

A single logical gateway can serve many workers. It is not necessarily a single server; deployment requires durable storage, transactional commits, authentication, access controls, backup/restore and independent acceptance. Do not expose local stdio MCP directly to an untrusted network.

## Hierarchical sandbox verification

Use the proposed [RB-SBX/1 sandbox contract](references/sandbox-verification.md) for controller/worker leases, independent engineering and mathematical checks, bounded parallelism, resource reclamation and evidence retention. It is a draft interface, not an implemented isolation provider.

## Cross-domain meaning relations (P0)

Build the [RB-MEANING/1 meaning graph](references/meaning-relations.md) alongside reliable scoped memory and the protected goal map. Capture compact, source-linked propositions and typed cross-domain relationships; trigger authorized, bounded recall at meaningful task checkpoints; retain conditions, contradictions and evidence status. Candidate discoveries must be independently reviewed and use the existing scope escalation gate before changing task direction. The reference defines same-model controlled comparisons against simpler retrieval baselines and mandatory integrity checks. A local reference implementation has passed synthetic component tests; see the [engineering receipt and matched pilot](references/meaning-pilot.md). Automatic recall triggers, runtime integration and real-workflow efficacy remain unverified; this is not a deployed feature or established scientific capability.

## Event-driven autonomy and human control (P0)

Use the [RB-LOOP/1 autonomy and interruption contract](references/autonomy-control.md) for completion-driven continuation, persisted human-priority pause/stop, independent supervisor enforcement, epoch-bound leases, explicit resume, bounded retries and resource budgets. Human stop is a mandatory gate; never let an autonomous event, restart or child completion clear it. This is a design specification; actual cancellation, scheduler integration and host enforcement require implementation and acceptance.

## Fixed-workload process runtime (experimental V3)

The [process runtime acceptance and negative-control report](references/process-v3-20261205.md) records actual Linux child-process isolation and integration tests for a fixed trusted hash workload. It is not a general agent sandbox. The control database can delay emergency stop; an independent owner-controlled latch and supervisor are mandatory production gates. Do not enable arbitrary code or replace existing scheduling based on these tests. The prior V2 reference is preserved.

## Independent control and bounded language activation (experimental V4)

The [V4 acceptance report](references/runtime-v4-20261205.md) records a separate owner stop channel, pidfd-tracked fixed-workload children, epoch fencing, completion quarantine and multilingual structural query recall from the trusted task activation hook. The 90 local synthetic regression tests passed; the language adapter is configurable phrase-to-feature mapping, not open-ended semantic understanding or autonomous discovery. Do not treat this as a deployed scheduler, general agent sandbox, or production safety guarantee. Private real-workflow validation remains required.

## Engineering continuity and recovery catalog (proposed)

Use the [RB-CAT/1 engineering continuity catalog](references/engineering-continuity-catalog.md) to recover historical design levels, dependencies, implementation and acceptance status, prior problems and solutions, and reuse candidates. Preserve source provenance, unresolved gaps and versioned checkpoints. Keep actual project records local; the public reference is a workflow specification, not an implemented full-history recovery engine.
