# Event-driven autonomy and human interruption (proposed RB-LOOP/1)

Purpose: allow a completed task to activate the next eligible task without waiting for periodic polling, while preserving unconditional authorized human intervention. This is a generic design contract, not a running scheduler.

## Control authority and state machine

An authenticated human control plane independent of the worker/model is authoritative. Persist the desired state and a monotonically increasing control epoch for each project; all task leases, queued continuation events and execution/commit decisions bind to the epoch. An authorized human can pause, stop, emergency-stop, inspect or explicitly resume the project or an individual branch without the model's cooperation. A global stop dominates child commands. Workers and automatic schedulers cannot clear a human stop, grant themselves more budget, or alter root goals or acceptance rules.

States: READY, RUNNING, VERIFYING, CHECKPOINTING, WAITING, PAUSING, PAUSED, STOPPING, STOPPED, COMPLETED, BLOCKED. Control intent and observed process state are separate. Never report STOPPED until the trusted supervisor confirms that affected processes have stopped or that remaining external operations have been accounted for. Report unresolved external operations explicitly.

- PAUSE: close admission and new scheduling immediately; invalidate old continuation events and affected leases; request cooperative cancellation/checkpoint, then enforce termination at a configured deadline. Preserve recoverable state.
- STOP: persist a human stop latch, close admission, invalidate pending continuations and leases, cancel running descendants, reconcile outstanding operations, preserve evidence and checkpoint where safe. Do not wait indefinitely for agent acknowledgement.
- EMERGENCY_STOP: close admission and initiate supervisor-enforced termination immediately. Do not delay for a checkpoint. Keep the last durable checkpoint and record uncertain work. No claim that irreversible external actions can be undone.
- RESUME: only an explicitly authorized human command clears a human stop/pause latch. Reconcile uncertain effects and current goal/dependency revisions first; issue fresh leases in the new epoch. Restart, heartbeat, queued events and child completion cannot implicitly resume.
- Human inspection and goal-change proposals remain available when execution is stopped; goal changes require owner approval and versioning.

Implement control admission and epoch checks at the actual execution boundary, including memory promotion, tool use, dispatch, commits and descendants. An operation already issued may be irreversible; prevent stale results from committing and reconcile actual effects rather than pretending cancellation rolled them back. Keep supervisor credentials and control sockets inaccessible to workers. Provide a host-side stop path when the ordinary gateway or model is unresponsive. If the authoritative control state cannot be read, fail closed for new work. Use a bounded lease and external watchdog for hung or disconnected workers; do not confuse this safety mechanism with hourly research scheduling.

## Event-driven continuation

On independently verified completion and durable checkpoint, atomically enqueue an idempotent continuation event with goal revision, control epoch, task/result IDs and dependencies. The next task consumes the event only if the current control intent, scope, dependencies, evidence and resource gates allow it. Use transactional outbox/reconciliation, stable event IDs, bounded queues and acknowledgement; duplicate delivery must not create duplicate execution. If blocked, wait for a relevant dependency/change event rather than repeated polling.

Require finite per-run wall time, operation count, compute/token budget, retry limits and a bounded chain of autonomous rounds. Detect repeated task/evidence signatures and no measurable progress; stop or enter BLOCKED after the configured allowance. Failed or uncertain actions cannot be blindly retried. Budget exhaustion, repeated failure and missing dependencies must not automatically reset limits. Any replenishment follows the authorized policy, and a human stop always wins. Do not run a permanent busy loop. On system restart, recover the persisted stop latch before processing queued events.

## Required acceptance

Before production, test pause/stop during dispatch, computation, verification and commit; concurrent stop versus auto-continuation; cancellation of nested descendants; hung/noncooperative workers; process restart with a latched stop; stale or duplicate events; controller outage; explicit authorized resume; bounded retries and progress detection; evidence retention; and uncertain external effects. Measure stop acknowledgement and actual quiescence latency separately. Verify real host enforcement, not only state-machine return codes. Test individual-branch and global stop separately. Test that a model cannot self-resume. Use synthetic public fixtures; no private data. Preserve prior scheduler behavior until the replacement has passed real integration and recovery tests.

Status: specification only. No deployed control plane, supervisor, process isolation, cancellation mechanism or autonomous event scheduler is asserted by this document.
