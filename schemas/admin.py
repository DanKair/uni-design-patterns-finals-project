import ipaddress
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BlockIpRequest(BaseModel):
    ip: str
    hours: int = Field(default=24, ge=1, le=24 * 365)
    reason: str = Field(default="manual", max_length=100)

    @field_validator("ip")
    @classmethod
    def valid_ip(cls, ip: str) -> str:
        return str(ipaddress.ip_address(ip.strip()))  # raises on garbage like "1.2.3"


class BlockedIpResponse(BaseModel):
    ip: str
    reason: str
    expires_in_seconds: int

    model_config = ConfigDict(from_attributes=True)


class AuditLogResponse(BaseModel):
    id: int
    event: str
    user_id: Optional[int]
    ip_address: Optional[str]
    details: dict
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
