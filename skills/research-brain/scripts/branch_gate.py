"""RB-GATE/1: proposal gate reference component, not a sandbox or auth provider.

The trusted controller/gateway supplies actor identity and owns all state.
This pure state transition function cannot enforce tool or filesystem access
by itself; the real gateway must call it before consequential operations and
persist each accepted transition atomically with an authenticated event.
"""
from copy import deepcopy


class GateDenied(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise GateDenied(message)


def apply(state, actor, event, *, expected_revision):
    """Return a new state; never mutate the input. State belongs to the gateway."""
    s = deepcopy(state)
    require(expected_revision == s["revision"], "stale revision")
    require(s["controller"] != s["worker"], "identities must be distinct")
    kind = event.get("kind")
    pid = event.get("proposal_id")
    if kind == "discover":
        require(actor == s["worker"], "worker only")
        require(isinstance(pid, str) and 0 < len(pid) <= 128, "invalid proposal ID")
        require(pid not in s["proposals"], "duplicate proposal")
        require(event.get("goal_revision") == s["goal_revision"], "stale goal")
        for field in ("problem", "evidence_ref", "impact", "requested_scope"):
            require(isinstance(event.get(field), str) and 0 < len(event[field].strip()) <= 4096,
                    "missing or oversized " + field)
        s["proposals"][pid] = {k: event[k] for k in
                                ("problem", "evidence_ref", "impact", "requested_scope")}
        s["proposals"][pid].update(status="PENDING", base_goal=s["goal_revision"])
    elif kind == "decide":
        require(actor == s["controller"], "controller only")
        p = s["proposals"].get(pid)
        require(p is not None and p["status"] == "PENDING", "proposal not pending")
        require(p["base_goal"] == s["goal_revision"], "proposal needs revalidation")
        require(event.get("decision") in ("APPROVE", "REJECT", "DEFER"), "invalid decision")
        require(isinstance(event.get("reason"), str) and 0 < len(event["reason"].strip()) <= 4096,
                "decision needs reason")
        if event["decision"] == "APPROVE":
            scope = event.get("approved_scope")
            require(scope == p["requested_scope"], "changed scope requires a new proposal")
            # Scope identifiers are opaque. Real gateway separately enforces permissions.
            if scope not in s["approved_scopes"]:
                s["approved_scopes"].append(scope)
            s["contract_revision"] += 1
            p["approved_contract"] = s["contract_revision"]
        p["status"] = event["decision"]
        p["reason"] = event["reason"]
    elif kind == "resume_deferred":
        require(actor == s["controller"], "controller only")
        p = s["proposals"].get(pid)
        require(p is not None and p["status"] == "DEFER", "proposal not deferred")
        require(p["base_goal"] == s["goal_revision"], "proposal needs revalidation")
        p["status"] = "PENDING"
    else:
        raise GateDenied("unknown event")
    s["revision"] += 1
    return s


def check_scope(state, actor, scope, *, contract_revision, goal_revision):
    """Check a requested scope; not a tool authorization or semantic proof."""
    require(actor == state["worker"], "wrong worker")
    require(goal_revision == state["goal_revision"], "stale goal")
    require(contract_revision == state["contract_revision"], "stale contract")
    require(scope in state["approved_scopes"], "unapproved scope")
    return True
