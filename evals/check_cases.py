"""Check scenario inputs and optionally show one initial task. Never run a model or reveal grading notes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PureWindowsPath
import sys

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from check_records import local, read, require


def validate_cases(bank):
    cases = bank.get("evals")
    require(isinstance(cases, list) and cases, "Empty or invalid scenario bank")
    ids = set()
    for case in cases:
        require(isinstance(case, dict), "Each scenario must be an object")
        number = case.get("id")
        require(type(number) is int and number >= 0 and number not in ids, "Invalid or duplicate scenario ID")
        ids.add(number)
        criteria = case.get("expectations")
        require(isinstance(criteria, list) and criteria and all(
            isinstance(x, str) and x.strip() for x in [case.get("prompt"), case.get("expected_output"),
                                                       case.get("follow_up", "-"), *criteria]),
            f"Incomplete instructions or evaluation criteria for case {number}")
        files = case.get("files", [])
        require(isinstance(files, list) and all(isinstance(k, str) for k in files)
                and len(set(files)) == len(files), f"Invalid file list for case {number}")
        for ref in files:
            location(ref)
    return cases


def location(ref):
    # Local-only scenarios originally reference the project three levels above the skill.
    external = ref.startswith("../../../")
    name = ref.removeprefix("../../../")
    require(name.strip() == name and not any(c in name for c in "\\:#\x00")
            and not PureWindowsPath(name).anchor and all(p not in {"", ".", ".."} for p in name.split("/")),
            "Invalid scenario input path")
    return ("project" if external else "skill"), name


def inventory(root, *, project=None, number=None):
    bank = read(root/"evals/evals.json")
    cases = validate_cases(bank)
    if number is not None:
        cases = [item for item in cases if item["id"] == number]
        require(type(number) is int and cases, f"Unknown scenario ID: {number}")
    if project is not None:
        require(project.is_dir(), "Project directory not found")
    ready, blocked = [], []
    result = {"cases_checked":len(cases), "ready_ids":ready, "unavailable":blocked,
              "cases_run":0, "scope":"只核对题目格式和输入文件是否齐备，未执行任务或评分。"}
    for case in cases:
        missing, files = [], []
        for ref in case.get("files", []):
            base, name = location(ref)
            entry = {"base":base, "path":name}
            folder = project if base == "project" else root
            if folder is None:
                missing.append({**entry, "reason":"project_required"})
                continue
            try:
                local(folder, name)
            except (OSError, RuntimeError, ValueError):
                missing.append({**entry, "reason":"missing_empty_or_outside_root"})
            else:
                files.append(entry)
        if missing:
            blocked.append({"id":case["id"], "inputs":missing})
        else:
            ready.append(case["id"])
            if number is not None:
                result["task"] = {"id":number, "prompt":case["prompt"], "files":files}
    result.update(status="incomplete" if blocked else "inputs_ready", ready_count=len(ready))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=int, help="Only prepare this initial task, excluding answers and follow-up")
    parser.add_argument("--project", type=Path, help="Explicit project root for local-only materials")
    args = parser.parse_args()
    try:
        result = inventory(SKILL, project=args.project, number=args.case)
    except (OSError, ValueError, RuntimeError) as error:
        result = {"status":"failed", "cases_run":0, "issue":str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"inputs_ready":0, "failed":1, "incomplete":2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
