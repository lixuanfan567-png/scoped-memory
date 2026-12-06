# Engineering continuity catalog (proposed RB-CAT/1)

This is a generic, project-independent recovery and handoff protocol. Store actual project records in the authorized local instance. Public fixtures must be synthetic; this reference does not authorize access, publication, or changes to project sources.

## Recovery procedure

1. Enumerate authorized historical documents, diagrams, project snapshots, source files, test reports, failure reports and dialogue-derived decisions. Retain originals and provenance. Maintain a scan cursor and a missing-source register; a missing record is not proof that a mechanism never existed.
2. Recover a hierarchical design map. Assign stable IDs to every design level and component. Record typed edges (requires, implements, tests, contradicts, supersedes, derived-from), their direction, versions and evidence. Keep the historical chronology even when a newer design replaces an older one.
3. Separate proposed concepts, specified interfaces, implementations, component tests, integration tests, independent acceptance and deployment. These are different claims with different evidence requirements.
4. Record each historical problem, rejected approach, adopted resolution, justification and remaining uncertainty. Link to the relevant design, implementation and test. Check prior implementations before opening new development tasks.
5. Reconcile contradictions and unresolved sources. Freeze an append-only, hash-addressed snapshot of the catalog; future corrections reference the previous version rather than silently overwriting it. Preserve negative evidence. A snapshot hash demonstrates identity, not scientific validity.

## Record parameters

- Source: source_id, authorized_locator, revision, content_hash, observed_at, coverage, retrieval_status.
- Design: design_id, parent_design_id, revision, title, responsibility, source_refs, lifecycle_status, dependencies.
- Dependency: edge_id, source_design_id, target_design_id, edge_type, required_revision, evidence_refs, review_status.
- Problem: problem_id, affected_design_ids, observed_symptoms, rejected_attempts, resolution_ref, verification_refs, remaining_blockers.
- Implementation: implementation_id, design_id, source_refs, test_refs, acceptance_refs, integration_state, reuse_decision.
- Handoff: project_id, catalog_revision, scan_cursor, verified_source_count, unresolved_source_count, current_task, next_action, expected_parent_revision.

Lifecycle and acceptance state must not be inferred from filenames alone. Candidate relationships and unverified observations remain labeled. If ranking signals are introduced, record their definitions, version, units, source and evaluation independently; do not confuse recency or novelty with evidence strength.

## Reuse and acceptance

Classify a component as reuse as-is, adapt, integrate, re-verify, or missing. Require an existing implementation and applicable evidence before declaring reuse as-is. Record source coverage and unresolved dependencies before declaring recovery complete. Check that a restart recovers the same versioned task and catalog, that stale writes and duplicates are rejected, and that a partial scan cannot be mistaken for complete coverage.

This is a draft reference, not a claim of implemented automation. Use existing EIR/1 and Scoped Memory facilities where applicable and test any new catalog integration separately.
