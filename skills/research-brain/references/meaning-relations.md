# Meaning relations and bounded associative recall (proposed RB-MEANING/1)

Priority: P0, alongside reliable scoped memory and the protected goal map. This is a design and evaluation protocol, not a claim of implemented associative discovery or improved scientific ability.

## Purpose

Long-running research and engineering can lose useful relationships when work moves across disciplines, sessions, agents or local task contexts. Preserve compact, recoverable meaning and relationships independently of any single conversation. The vertical goal tree constrains work; the horizontal relation graph supports comparison and discovery; source references support exact authorized readback. The graph may suggest new directions but cannot expand execution scope or edit the root goal.

## Compact records

A meaning unit: stable unit ID, project/instance/owner ID, version, one concise proposition, domain IDs, structural features (entities, relation, conditions, transformation, invariants when applicable), evidence status, source ID/version/hash and exact locator, goal-node references, supersedes link.

A relation: stable relation ID, owner, endpoint IDs and versions (two or more), typed relation (analogy, candidate correspondence, verified equivalence, dependency, contradiction, shared invariant, or other explicitly defined type), short rationale, conditions and differences, evidence references, review status, trigger features, and version.

Do not conflate verbal similarity, structural resemblance, empirical support and formal equivalence. Keep a proposition's epistemic status separate from the status of its relations. One unit may have many relations. Preserve independent negative results, rejected links, uncertainty and conditions. Record corrections as new versions and mark affected links stale. Cross-instance references retain original ownership and require explicit, revocable read access. A link does not confer access to its endpoints or source artifacts.

The original approved source remains intact in its private storage. The meaning unit is deliberately lossy; its source locator and fingerprint permit exact recovery and correction. If the source is unavailable or cannot be verified, label the unit accordingly, do not fabricate provenance. Do not send actual project sources, private conversations or credentials to the public repository.

## Capture and automatic recall

1. At meaningful discussion/task checkpoints, propose one or more concise atomic units and typed relations. Preserve consequential conditions, uncertainty and counterexamples even if more than one sentence is needed. Avoid repeatedly extracting unchanged sources using source fingerprints and cursors.
2. Index normalized structural features and domain labels as well as text. Explicitly allow multi-domain associations and contrasts, not just nearest-neighbor text similarity. Use a small typed graph and ordinary local indexes first; embeddings are optional and must be compared against simpler retrieval.
3. On a new task, relevant operation or result checkpoint, load the protected goal contract and a bounded graph query derived from the current problem. Check existing memory before any historical rescan. Search direct matches, then a bounded relation expansion and cross-domain candidates. Rank by goal relevance, structural match, evidence quality and novelty; reserve a small exploration allowance so rare relevant connections are not suppressed by popularity. Do not require continuous polling.
4. Return compact propositions with relation type, reason for retrieval, important conditions, evidence status, owner/version and source locator. Keep contradictions and limitations attached. Never silently truncate essential constraints. Enforce authorization before traversal, ranking and output; do not leak even the existence of inaccessible nodes via counts or paths. Apply byte/token budgets, fan-out and depth limits; show authorized pagination or omissions explicitly.
5. Compare relevant units from multiple disciplines (including three to five when warranted, not as a quota). Ask what is preserved, transformed, different, or falsifiable. Retrieve original sources only when needed. Newly suggested links enter a candidate area, not the accepted evidence ledger.
6. Independent review checks sources, conditions, counterexamples and reproducibility. Only the controller admits validated relations with the appropriate epistemic label. A promising new direction uses RB-GATE/1 escalation; no self-approval. Record compact admission/rejection events through the existing audit protocol.

## Controlled evaluation

Hypothesis: with the same model and bounded resources, relation-aware, triggered recall improves long-run cross-domain reuse and validated discovery without excessive context or false links. Do not claim success from retrieval quality alone.

Use identical model/version, frozen tasks and source corpus, comparable inference/tool budgets, randomized or counterbalanced task ordering, multiple seeds where relevant, and blinded independent scoring. Freeze thresholds and the scoring rubric before running the held-out set. Include tasks requiring known relations, genuinely novel candidate links, misleading analogies, negative findings, revision, interruption/restart, and concurrent cross-owner workers. Use synthetic public fixtures for repository tests; real research evaluation stays private.

Compare:
- A: ordinary bounded scoped memory with lexical/text retrieval.
- B: compact meaning units plus bounded text retrieval (no relation expansion).
- C: the same units plus typed relation expansion and trigger-driven recall.
- D (optional): larger context or ordinary embedding retrieval matched for resources, to test whether a simpler alternative is sufficient.

Measure known-relation precision/recall at the same context budget; recovery accuracy after interruption; exact source readback; rate of independently validated novel links per task and per inference cost; misleading relation acceptance; missed conditions and contradictions; duplicate scans; goal drift and unauthorized actions; actual model input tokens, latency, storage growth and review cost. Separate known-link retrieval from novel-link discovery and measure false positives. Record denominators, uncertainty, failures and limitations. A useful result requires better validated research outcomes or equivalent outcomes with lower cost, not just more retrieved links. Security and evidence integrity are mandatory gates, not trade-offs.

Initial engineering acceptance: prove bounded retrieval across several domains, exact source recovery and correction, no cross-owner leakage, rejection of invalid analogies as verified conclusions, stale-link invalidation, restart recovery, and preservation of root goal/authorization. Then conduct the controlled comparison above. This protocol does not establish scientific equivalence between disciplines or guarantee autonomous discoveries.

## Status

A local [reference graph](../scripts/meaning_graph.py) now implements explicitly tagged units, versioned source readback, typed accepted relations, bounded traversal and revocable ownership-based read grants. Its [11 synthetic tests](../scripts/test_meaning_graph.py) passed on an independently rerun matching local copy; see the [engineering receipt and controlled pilot](meaning-pilot.md) for exact blob identities, measured byte counts, limitations and the proposed real-workflow evaluation. Automatic capture, task-event recall, candidate discovery, authenticated gateway integration, actual model-token evaluation and private real-workflow validation are not yet implemented or completed. The tests do not establish scientific discovery capability.
