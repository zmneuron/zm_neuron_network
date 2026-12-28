"""Check data independence at the level required by a scientific claim."""
from __future__ import annotations


_LEVEL_KEYS = {"protocol": "protocol_id", "cell": "cell_id", "animal": "animal_id", "donor": "donor_id"}


def _lineage(row, key):
    value = row.get(key)
    if value is None and isinstance(row.get("lineage"), dict):
        value = row["lineage"].get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def audit_independence(left, right, *, level):
    if level not in _LEVEL_KEYS:
        raise ValueError(f"unknown independence level: {level}")
    key = _LEVEL_KEYS[level]
    left_id, right_id = _lineage(left, key), _lineage(right, key)
    if not left_id or not right_id:
        return {"status": "not_evaluated", "reason": f"{key} is missing"}
    if left_id == right_id:
        return {"status": "overlap", "level": level, "key": key, "value": left_id}
    return {"status": "disjoint", "level": level, "key": key}


def audit_split(rows, *, level, split_key="role"):
    if not isinstance(rows, list) or not rows:
        raise ValueError("rows must be a nonempty list")
    if level not in _LEVEL_KEYS:
        raise ValueError(f"unknown independence level: {level}")
    key = _LEVEL_KEYS[level]
    by_value = {}
    unknown = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each lineage row must be an object")
        value = _lineage(row, key)
        role = row.get(split_key)
        if not isinstance(role, str) or not role.strip():
            raise ValueError(f"missing {split_key}")
        if not value:
            unknown.append(row.get("observation_id", "<unknown>"))
            continue
        by_value.setdefault(value, set()).add(role.strip())
    overlaps = {value: sorted(roles) for value, roles in by_value.items() if len(roles) > 1}
    return {"status": "not_evaluated" if unknown else ("overlap" if overlaps else "disjoint"),
            "level": level, "overlaps": overlaps, "unknown_observations": unknown}
