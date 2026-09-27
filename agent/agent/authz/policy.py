from .models import AccessContext, PermissionDecision, ResourcePolicy


class PolicyEngine:
    """Deterministic deny-by-default resource policy evaluator."""

    def decide(self, context: AccessContext, action: str, policy: ResourcePolicy) -> PermissionDecision:
        if context.tenant_id != policy.tenant_id:
            return PermissionDecision(allowed=False, action=action, resource_id=policy.resource_id, reason="tenant_mismatch", policy_version=context.policy_version)
        if not context.can(action, policy.resource_id):
            return PermissionDecision(allowed=False, action=action, resource_id=policy.resource_id, reason="permission_denied", policy_version=context.policy_version)
        if (
            policy.required_permissions
            and "*" not in context.permissions
            and not policy.required_permissions.issubset(context.permissions)
        ):
            return PermissionDecision(allowed=False, action=action, resource_id=policy.resource_id, reason="required_permission_missing", policy_version=context.policy_version)
        if policy.allowed_roles and not (policy.allowed_roles & context.roles):
            return PermissionDecision(allowed=False, action=action, resource_id=policy.resource_id, reason="role_denied", policy_version=context.policy_version)
        return PermissionDecision(allowed=True, action=action, resource_id=policy.resource_id, reason="allowed", policy_version=context.policy_version)

    def require(self, context: AccessContext, action: str, policy: ResourcePolicy) -> None:
        decision = self.decide(context, action, policy)
        if not decision.allowed:
            raise PermissionError(f"{decision.reason}: {policy.resource_id}")
