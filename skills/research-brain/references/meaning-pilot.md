# RB-MEANING/1 — engineering receipt and private-workflow pilot

Status: reference component tested; real-workflow comparison not started. This file contains only generic procedures and synthetic fixture observations, not private project material.

## Reproducible engineering receipt

Repository blobs tested:
- scripts/meaning_graph.py: be74f6251ac444be981053559d6e5a81c79c6a17
- scripts/test_meaning_graph.py: 316acc8f7c832a61ab3fc0c24726bba33791dd95

From the scripts directory run `python -m unittest -v test_meaning_graph`. A local rerun against these exact Git blob identities passed all 11 tests. Covered: known multi-domain traversal, candidate/rejected-edge exclusion, reviewer/controller separation, separately authorized source readback, corrupt source detection, hidden endpoint exclusion on revocation, version invalidation, byte budget and restart, bounded depth/fan-out, concurrent compare-and-set revision and input limits. These are synthetic reference-component tests, not adversarial OS isolation, model-token benchmarks or end-to-end scientific validation.

On the same four-domain synthetic fixture, the exact compact JSON output was:

| Byte cap | Direct matching: domains / bytes | One-hop relations: domains / bytes |
|---:|---:|---:|
| 512 | 1 / 264 | 1 / 263 |
| 1024 | 1 / 264 | 3 / 1019 |
| 2048 | 1 / 264 | 4 / 1402 |
| 4096 | 1 / 264 | 4 / 1402 |

The extra domains are reached through pre-registered, reviewed synthetic links. This is a known-link retrieval check, not novel discovery, real-world precision, or proof of reduced total context. Larger retrieval can cost more; compare against equivalent task outcomes and measure actual model tokens.

## Mandatory gaps before real deployment

The caller currently supplies normalized tags explicitly; automatic semantic capture, task-event triggering, new candidate discovery and goal-aware ranking are not implemented. The graph is a separate local SQLite reference, not yet connected to the protected goal, transactional audit, scheduler or scoped-memory gateway. Actor identities are trusted host inputs, not authenticated by this component; grants are revocable but not time-limited. A reviewer decision is a workflow status, not a verified mathematical proof. Source bytes are bounded inline fixtures (not an integrated private source archive); no general artifact locator resolver or retrieval pagination is provided. Byte caps do not guarantee model token caps. A user-level process or arbitrary shell must not be given direct access to the database. No real research evidence has been assessed by these tests.

## Pilot P1: matched, isolated real-workflow evaluation

Run inside an authorized private project environment. Never upload its sources, task IDs, outputs, reviewer labels or memory database into this public repository. Freeze a manifest of the existing memory snapshot, source hashes, root goal revision, task set, model version, budget, scoring rules and runner version before exposing the held-out tasks to any arm. Use prior memory and its coverage map first; recover only missing authorized sources by exact ID/range. Do not rescan the entire archive or treat conversation recollections as original evidence.

Initial pilot: 12 held-out tasks, four in each of three categories: (1) recover an already documented cross-domain relation after a task/session switch; (2) distinguish a real structural relationship or counterexample from a misleading analogy, including candidate novel links; (3) resume interrupted/parallel work with a corrected or revoked relation, checking source integrity and goal scope. Include negative cases in every applicable category. Use a separate calibration set to tune retrieval; do not tune on held-out outcomes.

Run each task in three fresh isolated copies of the same authorized snapshot (36 task-runs for the pilot):
- A: conventional scoped text recall over the same underlying source information.
- B: compact meaning units with direct retrieval, without graph expansion.
- C: the same units with typed graph traversal and task-event recall.

Provide equivalent source access, identical model/version and instructions apart from the feature under test, matched total token/tool/time ceilings, identical task contracts, counterbalanced order, and no sharing of discoveries between arms. Count retrieval, extraction, review, and source readback costs rather than hiding them. Do not claim C's automatic-trigger capability until its adapter exists and is exercised; a manually supplied tag experiment may be reported separately as a retrieval-only check.

A blinded independent reviewer, using a frozen rubric and original evidence, marks each recovered known relation, its source and limitations, new candidate, validated new relation, false link, and task completion. Scientific claims require discipline-appropriate independent evidence, not just judge agreement. Track misses, false positives, repeated scans, state recovery, unauthorized exposures, goal drift, input/output tokens, latency, storage growth and verification costs. Keep per-task paired results and negative outcomes; report uncertainty rather than significance claims from a small pilot.

Proposed pre-run pilot decision rules (not observed results): zero unauthorized disclosures, zero unauthorized goal changes, zero promotion of unsupported relations as verified facts, and exact hashes for every source actually recovered. All are mandatory. For an effectiveness signal, C should recover at least two additional correctly supported relevant cross-domain relations across the four known-link tasks compared with B at matched budget, without worse false-link acceptance or task completion; alternatively, match validated task outcomes and reduce total measured input tokens by at least 20% versus B, with no safety regression. Record outcomes against A as well. These are provisional engineering thresholds, not statistical evidence of general superiority. Fix the chosen rule in the private manifest before running; changes require a new pilot revision and held-out tasks. If the pilot is promising, repeat across fresh tasks, seeds and real workflows with an independently specified statistical analysis before making a broad capability claim.

## Next execution gates

Implement the trusted task-event adapter and authorization boundary; verify it on synthetic tasks first. Then prepare the frozen private memory/source manifest, held-out tasks and independent reviewers; run the three arms; independently assess and preserve results including failures. Separate this external-brain evaluation from whether any underlying scientific theory is correct. No private real-workflow results exist in this receipt.
