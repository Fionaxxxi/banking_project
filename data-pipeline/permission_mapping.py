"""Map remote platform principals to local user/department ACL entries."""
from __future__ import annotations
import json
from pathlib import Path


def load_mapping(path: str | None) -> dict:
    if not path:
        return {}
    file = Path(path)
    if not file.exists():
        raise FileNotFoundError(f"permission mapping file not found: {file}")
    payload = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("permission mapping must be a JSON object")
    return payload


def map_principals(platform: str, principals: list[dict], mapping: dict) -> list[tuple[str, str]]:
    platform_map = mapping.get(platform, {}) if isinstance(mapping, dict) else {}
    users, groups = platform_map.get("users", {}), platform_map.get("groups", {})
    entries: list[tuple[str, str]] = []
    for principal in principals:
        kind, remote_id = str(principal.get("type", "")).lower(), str(principal.get("id", ""))
        local_id = (users if kind == "user" else groups).get(remote_id)
        if local_id:
            entry = ("user" if kind == "user" else "department", str(local_id))
            if entry not in entries:
                entries.append(entry)
    return entries
