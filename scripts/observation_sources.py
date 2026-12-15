"""Compare study origins and observation membership before and across rounds."""
from __future__ import annotations

from pathlib import Path

from check_records import fingerprint, require


def source_files(root, row):
    files = row.get("files", [])
    require(isinstance(files, list), "Dataset files must be a list")
    paths = set()
    for ref in [row.get("source_ref"), *files]:
        if ref:
            require(isinstance(ref, str), "Invalid observation reference")
            path = (root / ref.split("#", 1)[0]).resolve()
            require(path.is_relative_to(root), "Observation file outside project: " + ref)
            paths.add(path)
    return paths


def source_hashes(root, row, cache, recorded=None):
    hashes = set()
    for path in source_files(root, row):
        ref = path.relative_to(root).as_posix()
        digest = (recorded or {}).get(ref)
        if path.is_file():
            if path not in cache:
                cache[path] = fingerprint(path)
            require(not digest or cache[path] == digest, "Previously registered observation changed: " + ref)
            digest = cache[path]
        if digest:
            hashes.add(digest)
        elif row.get("available") and recorded is not None:
            raise ValueError("Cannot identify the original observation file: " + ref)
    return hashes


def _id(row, key):
    value = row.get(key)
    if value is None:
        return ""
    require(isinstance(value, str) and value.strip(), f"Empty or invalid observation {key}")
    return value.strip()


def observation_ids(row):
    values = row.get("observation_ids", [])
    require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values),
            "Invalid observation IDs")
    normalized = {v.strip() for v in values}
    require(len(normalized) == len(values), "Duplicate observation IDs")
    return normalized


def same_source(root, left, right):
    if any(_id(left, key) and _id(left, key) == _id(right, key) for key in ("id", "source_id")):
        return True
    a, b = source_files(root, left), source_files(root, right)
    return bool(a & b) or any(x.is_file() and x.stat().st_nlink > 1 and y.is_file() and x.samefile(y)
                              for x in a for y in b)


def observations_overlap(root, left, right, *, compare_content=True):
    """Declared disjoint units may come from one source. Verify membership separately."""
    root = Path(root).resolve()
    a, b = observation_ids(left), observation_ids(right)
    if a and b and a.isdisjoint(b):
        return False
    if same_source(root, left, right):
        return True
    if not compare_content:
        return False
    cache = {}
    return bool(source_hashes(root, left, cache) & source_hashes(root, right, cache))
