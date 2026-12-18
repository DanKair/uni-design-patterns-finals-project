"""Admin security API: IP blacklist management and the audit log."""
from fastapi import APIRouter, Depends, Request, status

from core.dependencies import AdminUser, AuditSvc, Client, IpBlacklistSvc, require_admin
from exceptions.domain import NotFoundError, ValidationError
from schemas.admin import AuditLogResponse, BlockedIpResponse, BlockIpRequest

router = APIRouter(prefix="/api/admin", tags=["API · Admin"])


# Endpoint to check your IP address (as the server sees it, proxy-aware)
@router.get("/my-ip")
def api_my_ip(request: Request):
    return {"ip_address": request.state.client_ip}


@router.get("/blocked-ips", response_model=list[BlockedIpResponse], dependencies=[Depends(require_admin)])
def api_blocked_ips(ips: IpBlacklistSvc):
    return ips.list_blocked()


@router.post("/blocked-ips", status_code=status.HTTP_201_CREATED)
def api_block_ip(body: BlockIpRequest, admin: AdminUser, ips: IpBlacklistSvc, audit: AuditSvc, client: Client):
    """Bans an IP for `hours` (Redis key with TTL -> the ban lifts itself)."""
    if body.ip == client.ip:
        raise ValidationError("You can't block your own IP address")
    ips.block(body.ip, body.hours, body.reason)
    audit.log("security.ip_blocked", user_id=admin.user.id, ip=client.ip, target=body.ip,
              hours=body.hours, reason=body.reason)
    return {"status": "success", "message": f"IP {body.ip} is blocked for {body.hours} h."}


@router.delete("/blocked-ips/{ip}")
def api_unblock_ip(ip: str, admin: AdminUser, ips: IpBlacklistSvc, audit: AuditSvc, client: Client):
    if not ips.unblock(ip):
        raise NotFoundError("IP wasn't found in blacklist.")
    audit.log("security.ip_unblocked", user_id=admin.user.id, ip=client.ip, target=ip)
    return {"status": "success", "message": f"IP {ip} is unblocked"}


@router.get("/audit-log", response_model=list[AuditLogResponse], dependencies=[Depends(require_admin)])
def api_audit_log(audit: AuditSvc, limit: int = 100):
    return audit.latest(min(limit, 500))
