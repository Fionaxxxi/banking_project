"""Pure M0 state transition specification, not a production state machine."""

TRANSITIONS = {
    "uploaded": {"validating", "failed", "cancelled", "deleted"},
    "validating": {"parsing", "failed", "cancelled", "deleted"},
    "parsing": {"quality_review", "failed", "cancelled", "deleted"},
    "quality_review": {"chunking", "needs_review", "failed", "cancelled", "deleted"},
    "needs_review": {"quality_review", "failed", "cancelled", "deleted"},
    "chunking": {"indexing", "failed", "cancelled", "deleted"},
    "indexing": {"ready", "failed", "cancelled", "deleted"},
    "ready": {"active", "stale", "deleted"},
    "active": {"stale", "deleted"},
    "stale": {"deleted"},
    "failed": {"deleted"},
    "cancelled": {"deleted"},
    "deleted": set(),
}


def validate_transition(current, target, *, expected_generation, current_generation,
                        authorized, tombstoned, quality_accepted=False,
                        manifest_committed=False):
    if not authorized:
        return "permission_denied"
    if tombstoned and target != "deleted":
        return "source_invalidated"
    if expected_generation != current_generation:
        return "version_conflict"
    if target not in TRANSITIONS.get(current, set()):
        return "invalid_state_transition"
    if target == "active" and not (quality_accepted and manifest_committed):
        return "publication_not_ready"
    return None
