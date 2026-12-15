#!/usr/bin/env python3
"""Check pinned public GitHub skill sources; never install or adopt an update."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

if __name__ == "__main__" and getattr(sys.flags, "safe_path", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_records import parse_json, read

SKILL = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = SKILL / "references/external-skills/sources.json"


def relative_path(value):
    if not isinstance(value, str) or not value.strip() or "\\" in value or ":" in value or "\0" in value:
        raise ValueError("Invalid relative source path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or value != path.as_posix() or value == ".":
        raise ValueError("Invalid relative source path")
    return value


def validate_manifest(manifest):
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 2
            or not isinstance(manifest.get("sources"), list) or not manifest["sources"]):
        raise ValueError("Expected sources manifest schema_version 2")
    names = set()
    for source in manifest["sources"]:
        if not isinstance(source, dict):
            raise ValueError("Source entries must be objects")
        name = source.get("name")
        if not isinstance(name, str) or not name.strip() or name != name.strip() or name in names:
            raise ValueError("Source names must be nonempty and unique")
        names.add(name)
        repo = source.get("repository")
        if (not isinstance(repo, str) or not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", repo)
                or any(part in {".", ".."} for part in repo.split("/")[3:])):
            raise ValueError("Only public github.com repository URLs are supported")
        if not re.fullmatch(r"[0-9a-f]{40}", source["commit"]):
            raise ValueError("A full pinned commit is required")
        if not isinstance(source.get("files"), list) or not source["files"]:
            raise ValueError("Each source needs watched upstream files")
        if not isinstance(source.get("adaptations", []), list):
            raise ValueError("Adaptations must be a list of local files")
        paths = set()
        for entry in source["files"]:
            path = relative_path(entry["upstream_path"])
            if path in paths:
                raise ValueError("Duplicate watched upstream file")
            paths.add(path)
            if not re.fullmatch(r"[0-9a-f]{40}", entry["upstream_blob_sha"]):
                raise ValueError("Each watched file needs a pinned Git blob SHA")
        for entry in source.get("adaptations", []):
            if not isinstance(entry, dict) or "file" not in entry:
                raise ValueError("Each adaptation must name its local file")
        for entry in [*source["files"], *source.get("adaptations", [])]:
            if "file" in entry or "sha256" in entry:
                relative_path(entry.get("file"))
                if not re.fullmatch(r"[0-9a-f]{64}", entry.get("sha256", "")):
                    raise ValueError("Each local file needs a SHA-256 value")


def local_integrity(source, root):
    root = root.resolve()
    issues = []
    for entry in [*source["files"], *source.get("adaptations", [])]:
        if "file" not in entry:
            continue
        path = root / entry["file"]
        try:
            if not path.resolve().is_relative_to(root):
                issues.append({"file": entry["file"], "issue": "outside_bundle"})
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except (OSError, RuntimeError, ValueError):
            issues.append({"file": entry["file"], "issue": "unreadable"})
            continue
        if digest != entry["sha256"]:
            issues.append({"file": entry["file"], "issue": "changed"})
    return {"status": "failed" if issues else "verified", "issues": issues}


def get_json(endpoint, timeout=8):
    # No credentials, research content, shell commands or arbitrary hosts.
    request = Request("https://api.github.com" + endpoint, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "zm-neuron-network-source-check",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urlopen(request, timeout=timeout) as response:
        return parse_json(response.read())


def upstream_blobs(tree):
    """Only a complete tree with unambiguous entries can establish a deletion."""
    if (not isinstance(tree, dict) or tree.get("truncated") is not False
            or not isinstance(tree.get("tree"), list)):
        raise ValueError("Incomplete upstream tree")
    seen, blobs = set(), {}
    for item in tree["tree"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid upstream tree entry")
        path = item["path"]
        if (not isinstance(path, str) or not path or path in seen
                or item["type"] not in {"blob", "tree", "commit"}
                or not re.fullmatch(r"[0-9a-f]{40}", item["sha"])):
            raise ValueError("Invalid or ambiguous upstream tree entry")
        seen.add(path)
        if item["type"] == "blob" and item.get("mode") != "120000":
            blobs[path] = item["sha"]
    return blobs


def check_source(source, root, fetch):
    result = {
        "name": source["name"], "repository": source["repository"],
        "bundled_commit": source["commit"], "upstream_commit": None,
        "local_integrity": local_integrity(source, root),
        "status": "unverified", "changed_files": [], "error": None,
    }
    if fetch is None:
        result["status"] = "not_queried_by_request"
        return result
    repo = "/repos/" + source["repository"].removeprefix("https://github.com/")
    try:
        branch = fetch(repo)["default_branch"]
        if not isinstance(branch, str) or not branch.strip() or branch in {".", ".."}:
            raise ValueError("Invalid upstream branch")
        latest = fetch(repo + "/commits/" + quote(branch, safe=""))["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", latest):
            raise ValueError("Invalid upstream commit")
        result.update(upstream_commit=latest, default_branch=branch)
        if latest == source["commit"]:
            result["status"] = "unchanged"
            return result
        result["comparison_url"] = source["repository"] + "/compare/" + source["commit"] + "..." + latest
        blobs = upstream_blobs(fetch(repo + "/git/trees/" + latest + "?recursive=1"))
        for entry in source["files"]:
            path = entry["upstream_path"]
            current = blobs.get(path)
            if current != entry["upstream_blob_sha"]:
                result["changed_files"].append({
                    "path": path, "change": "modified" if current else "missing_or_nonfile",
                    "pinned_blob": entry["upstream_blob_sha"], "upstream_blob": current,
                    "pinned_url": source["repository"] + "/blob/" + source["commit"] + "/" + quote(path, safe="/"),
                    "upstream_url": source["repository"] + "/blob/" + latest + "/" + quote(path, safe="/"),
                })
        result["status"] = "update_available" if result["changed_files"] else "repository_updated"
    except HTTPError as error:
        result["error"] = "github_http_" + str(error.code)
    except (URLError, TimeoutError, OSError):
        result["error"] = "network_unavailable"
    except (KeyError, TypeError, ValueError):
        result["error"] = "incomplete_or_invalid_upstream_response"
    return result


def make_report(manifest, root, active, fetch=get_json):
    validate_manifest(manifest)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda source: check_source(source, root, fetch), manifest["sources"]))
    complete = all(r["status"] in {"unchanged", "repository_updated", "update_available"}
                   and r["local_integrity"]["status"] == "verified" for r in results)
    return {
        "schema_version": 1,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "version_check_status": "completed" if complete else "incomplete",
        "check_method": ("local_file_digests_only" if fetch is None
                         else "live_public_github_api_and_local_file_digests"),
        "sources": results,
        "semantic_review": {
            "status": "required", "active_skills": list(dict.fromkeys(active)),
            "checked_rule_pairs": [], "findings": [], "adoption_decisions": [],
            "unresolved": [],
            "note": "The script does not assess instruction conflicts or adopt upstream updates. Read the adapter and actual changed instructions, then record the review.",
        },
    }


def write_report(path, report):
    path = path.resolve()
    if path.is_relative_to(SKILL):
        raise ValueError("Write invocation records in the research project, outside the shared skill")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--active", action="append", default=[])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--offline", action="store_true",
                        help="Check local files only. Upstream remains not_queried_by_request (exit 2).")
    parser.add_argument("--timeout", type=float, default=8, help="Per-request timeout in seconds (1 to 30)")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 30:
        parser.error("--timeout must be between 1 and 30 seconds")
    try:
        manifest = read(args.manifest)
        report = make_report(manifest, args.manifest.resolve().parent,
                             args.active or ["zm_neuron_network"],
                             None if args.offline else lambda endpoint: get_json(endpoint, args.timeout))
        if args.output:
            write_report(args.output, report)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print("Source check input/output error: " + str(error), file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["version_check_status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
