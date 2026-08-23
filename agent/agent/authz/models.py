from __future__ import annotations

from enum import StrEnum
from pydantic import BaseModel, Field


class DataClassification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class AccessContext(BaseModel):
    user_id: str = "anonymous"
    tenant_id: str = "default"
    roles: set[str] = Field(default_factory=set)
    permissions: set[str] = Field(default_factory=set)
    allowed_resource_ids: set[str] | None = None
    max_classification: DataClassification = DataClassification.INTERNAL
    policy_version: str = "v1"
    trace_id: str = ""

    @classmethod
    def from_headers(cls, headers: dict[str, str], *, trace_id: str = "") -> "AccessContext":
        permissions = {item.strip() for item in headers.get("x-permissions", "").split(",") if item.strip()}
        roles = {item.strip() for item in headers.get("x-roles", "").split(",") if item.strip()}
        resource_ids = headers.get("x-resource-ids")
        return cls(user_id=headers.get("x-user-id", "anonymous"), tenant_id=headers.get("x-tenant-id", "default"), permissions=permissions, roles=roles, allowed_resource_ids=set(resource_ids.split(",")) if resource_ids else None, policy_version=headers.get("x-policy-version", "v1"), trace_id=trace_id)

    def can(self, action: str, resource_id: str | None = None) -> bool:
        if "*" in self.permissions or action in self.permissions:
            allowed = self.allowed_resource_ids
            return allowed is None or resource_id is None or resource_id in allowed
        return False


class ResourcePolicy(BaseModel):
    resource_id: str
    tenant_id: str = "default"
    required_permissions: set[str] = Field(default_factory=set)
    classification: DataClassification = DataClassification.INTERNAL
    allowed_roles: set[str] = Field(default_factory=set)


class PermissionDecision(BaseModel):
    allowed: bool
    action: str
    resource_id: str = ""
    reason: str = ""
    policy_version: str = "v1"
