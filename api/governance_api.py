"""Governance routes (TEAM-35). Logic lives in governance/; this file is HTTP only.

POST /v1/approvals is disabled (503) unless GOVERNANCE_TOKEN is set. Callers must send it as X-Governance-Token,
because the API has no user accounts yet.
GET /v1/audit-log and GET /v1/approvals are tenant-scoped: X-Manage-Token (comma list allowed) shows only entries
owned by those monitored products; X-Governance-Admin-Token equal to GOVERNANCE_ADMIN_TOKEN shows everything.
"""
import hmac
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from governance import audit, hooks, policy  # noqa: E402
from monitor import store  # noqa: E402

router = APIRouter(prefix="/v1", tags=["governance"])


def owned_pids(x_manage_token):
    tokens = [t.strip() for t in (x_manage_token or "").split(",") if t.strip()][:100]
    return store.pids_for_tokens(tokens) if tokens else []


def is_admin(x_governance_admin_token):
    admin = os.environ.get("GOVERNANCE_ADMIN_TOKEN")
    return bool(admin and x_governance_admin_token
                and hmac.compare_digest(x_governance_admin_token.encode(), admin.encode()))


def scope(x_manage_token, x_governance_admin_token):
    """None = admin (all entries); else the product ids this caller's manage token(s) own."""
    if is_admin(x_governance_admin_token):
        return None
    if not x_manage_token:
        raise HTTPException(401, "X-Manage-Token header required")
    pids = owned_pids(x_manage_token)
    if not pids:
        raise HTTPException(403, "invalid manage token")
    return pids


class ApprovalRequest(BaseModel):
    approval_id: str = Field(..., max_length=64)
    approver: str = Field(..., min_length=1, max_length=254)
    role: str = Field(..., max_length=64)
    approve: bool = True


class ConfirmRequest(BaseModel):
    record_id: str = Field(..., max_length=256)
    field: str = Field(..., max_length=128)
    value: Any
    actor: str = Field(..., min_length=1, max_length=254)
    approval_id: str | None = Field(None, max_length=64)


@router.get("/governance/policy")
def get_policy():
    return {"roles": policy.ROLES, "default": "deny", "actions": policy.POLICY}


@router.get("/audit-log")
def audit_log(limit: int = Query(100, ge=1, le=1000), x_manage_token: str | None = Header(None),
              x_governance_admin_token: str | None = Header(None)):
    return {"entries": audit.entries(limit, owners=scope(x_manage_token, x_governance_admin_token))}


@router.get("/approvals")
def pending_approvals(x_manage_token: str | None = Header(None), x_governance_admin_token: str | None = Header(None)):
    return {"pending": audit.pending(owners=scope(x_manage_token, x_governance_admin_token))}


@router.post("/approvals")
def decide(req: ApprovalRequest, x_governance_token: str | None = Header(None)):
    token = os.environ.get("GOVERNANCE_TOKEN")
    if not token:
        raise HTTPException(503, "approvals disabled: GOVERNANCE_TOKEN not set")
    # bytes: compare_digest raises TypeError (a 500) on non-ASCII str input
    if not x_governance_token or not hmac.compare_digest(x_governance_token.encode(), token.encode()):
        raise HTTPException(401, "invalid governance token")
    try:
        return policy.approve(req.approval_id, req.approver, req.role, req.approve)
    except policy.GovernanceError as e:
        raise HTTPException(409, str(e))


def acting_owner(record_id, x_manage_token, x_governance_admin_token):
    """Write routes that log to the audit trail and open approvals: the caller must hold the manage token of the
    product it acts on (401 missing, 403 not the owner), or the admin token. Returns the product's internal id, the
    tenant its rows are scoped to (None for an unmonitored record under admin)."""
    rid = str(record_id or "")
    pid = int(rid) if rid.isdigit() else store.pid_for(rid) if rid else None
    if is_admin(x_governance_admin_token):
        return pid
    if not x_manage_token:
        raise HTTPException(401, "X-Manage-Token header required")
    if pid is None or pid not in owned_pids(x_manage_token):
        raise HTTPException(403, "manage token does not own this product")
    return pid


@router.post("/predictions/confirm")
def confirm(req: ConfirmRequest, x_manage_token: str | None = Header(None),
            x_governance_admin_token: str | None = Header(None)):
    owner = acting_owner(req.record_id, x_manage_token, x_governance_admin_token)
    try:
        return hooks.confirm_prediction(req.record_id, req.field, req.value, req.actor, req.approval_id, owner)
    except policy.ApprovalRequired as e:
        raise HTTPException(403, {"detail": str(e), "approval_id": e.approval_id, "owner": e.owner})
