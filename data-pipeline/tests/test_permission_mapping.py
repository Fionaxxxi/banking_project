from permission_mapping import map_principals


def test_remote_users_and_groups_map_to_mixed_acl_and_unknowns_deny():
    mapping = {"confluence": {"users": {"u1": "alice"}, "groups": {"g1": "risk"}}}
    principals = [
        {"type": "user", "id": "u1"}, {"type": "group", "id": "g1"},
        {"type": "user", "id": "unknown"},
    ]
    assert map_principals("confluence", principals, mapping) == [("user", "alice"), ("department", "risk")]
