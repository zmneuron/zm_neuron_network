"""Create isolated run records and verify provenance/checks; never execute model code."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import copy
import os
import re
import statistics
import stat
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
import uuid
from datetime import datetime, timezone
from itertools import chain
from functools import wraps
from pathlib import Path, PurePosixPath, PureWindowsPath


def require(condition, message):
    if not condition:
        raise ValueError(message)


_review_reads = ContextVar("project_review_reads", default=None)


class _ReviewReads:
    """Share repeated reads in one read-only review. No facts survive the call."""

    def __init__(self, root):
        self.root = root
        self.paths = {}
        self.digests = {}
        self.changed = set()

    def observe(self, path, value):
        if self.digests.setdefault(path, value) != value:
            self.changed.add(path)

    def recheck(self):
        # Resolve again, then hash actual bytes even if size and timestamps agree.
        for ref, path in self.paths.items():
            require(local(self.root, ref) == path, f"检查期间文件指向已改变，请重新核对 {ref}")
        for path, digest in self.digests.items():
            require(path not in self.changed and _file_digest(path) == digest,
                    f"检查期间文件内容已改变，请重新核对 {path.name}")


def consistent_review(func):
    """Recheck the inputs once at the end of the outermost project review."""
    @wraps(func)
    def review(project, *args, **kwargs):
        root = Path(project).resolve()
        outer = _review_reads.get()
        if outer is not None and outer.root == root:
            return func(project, *args, **kwargs)
        inputs = _ReviewReads(root)
        token = _review_reads.set(inputs)
        try:
            result = func(project, *args, **kwargs)
        finally:
            _review_reads.reset(token)
        try:
            inputs.recheck()
        except (OSError, ValueError) as error:
            # A mixed-version report must never display stale axes or release a draft.
            return dict(status="failed", work_state="repair_required", consistent=False,
                        checkpoint=result.get("checkpoint"), phase=result.get("phase"),
                        issues=[*result.get("issues", []), str(error)], checks={}, axes={}, warnings=[],
                        goal_complete=False, final_model_ready=False, matches_real_data=False,
                        ready_to_deliver=False, ready_to_send=False, ready_to_send_final_model=False,
                        stage_report_ready_to_send=False, continue_now=True,
                        next_action="核实仍在写入的任务和本轮文件，待保存完成后重新检查。")
        return result
    return review


def local(root, reference):
    require(isinstance(reference, str) and bool(reference.strip()), "Missing file reference")
    session = _review_reads.get()
    ref = reference.split("#", 1)[0]
    if session is not None and root == session.root:
        if ref in session.paths:
            return session.paths[ref]
        root = session.root
    else:
        root = Path(root).resolve()
    path = (root / ref).resolve()
    require(path.is_relative_to(root), f"File outside project: {reference}")
    try:
        info = path.stat()
    except FileNotFoundError:
        raise ValueError(f"Missing or empty check artifact: {reference}") from None
    require(stat.S_ISREG(info.st_mode) and info.st_size > 0, f"Missing or empty check artifact: {reference}")
    if session is not None and root == session.root:
        session.paths[ref] = path
    return path


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _json_float(token):
    value = float(token)
    require(math.isfinite(value), f"Non-finite JSON value: {token}")
    if value == 0 and re.search("[1-9]", token.lower().partition("e")[0]):
        raise ValueError(f"Nonzero JSON value rounded to zero: {token}")
    return value


def parse_json(text):
    """Use the same unambiguous decoding for nested plans, records and scalar CSV fields."""
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_float=_json_float, parse_constant=_json_float)
    except RecursionError as error:
        raise ValueError("JSON nesting exceeds the reader's limit") from error


def read(path):
    try:
        payload = path.read_bytes()
        session = _review_reads.get()
        if session is not None and path.is_relative_to(session.root):
            session.observe(path, hashlib.sha256(payload).hexdigest())
        value = parse_json(payload.decode("utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from error
    require(isinstance(value, dict), f"Expected JSON object: {path.name}")
    return value


def csv_records(path, required=(), *, delimiter=","):
    """Yield source rows unchanged. A duplicate column must never silently win."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True, delimiter=delimiter)
        try:
            header = reader.fieldnames or []
            require(header and all(name.strip() for name in header) and len(header) == len(set(header))
                    and set(required) <= set(header), f"Missing or duplicate columns in {path.name}: {sorted(set(required) - set(header))}")
            for row in reader:
                require(None not in row and None not in row.values(), f"Malformed CSV row: {path.name}:{reader.line_num}")
                yield row
        except csv.Error as error:
            raise ValueError(f"Invalid CSV in {path.name}:{reader.line_num}: {error}") from error


def fingerprint(path):
    session = _review_reads.get()
    if session is not None and path.is_relative_to(session.root):
        if path not in session.digests:
            session.observe(path, _file_digest(path))
        return session.digests[path]
    return _file_digest(path)


def _file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def checked_files(root, values, label):
    require(isinstance(values, dict) and bool(values), f"Missing {label}")
    paths = set()
    for ref, digest in values.items():
        path = local(root, ref)
        require(isinstance(digest, str) and fingerprint(path) == digest,
                f"Changed artifact in {label}: {ref}; rerun the affected check")
        paths.add(path)
    return paths


def finite(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def event_tick(value, step, quantity):
    """Recover an integer grid index from a timestamp exported as text.

    Permit at most a millionth of one step of clock roundoff. Never move
    a positive event to time zero or round a fractional delay to a step.
    """
    ratio = value / step
    require(finite(ratio) and 0 <= ratio < 2**52 and (value == 0 or round(ratio) > 0)
            and abs(ratio - round(ratio)) <= 1e-6,
            f"{quantity} 不在固定时间网格上 ({value} ms)")
    return round(ratio)


def same_readout(actual, recorded):
    """Compare recomputed values, not biological acceptance intervals.

    Retain the absolute ceiling for large values. Near zero a fixed tolerance
    would allow an entire signal measured in amperes to disappear.
    """
    if not finite(actual) or not finite(recorded):
        return False
    if actual == recorded:
        return True
    return abs(actual - recorded) <= min(1e-9, 1e-12 * max(abs(actual), abs(recorded)))


def csv_number(text):
    """CSV readers otherwise turn out-of-range nonzero values into exact zero."""
    text = text.strip()
    value = float(text)
    require(math.isfinite(value), f"Non-finite number: {text}")
    if value == 0 and re.search("[1-9]", text.lower().partition("e")[0]):
        raise ValueError(f"Nonzero CSV value rounded to zero: {text}")
    return value


def pointer_tokens(path):
    require(isinstance(path, str) and path.startswith("/"), f"Config path must be a JSON pointer: {path!r}")
    require(not re.search(r"~(?![01])", path), f"Invalid JSON pointer escape in {path!r}")
    return [token.replace("~1", "/").replace("~0", "~") for token in path[1:].split("/")]


def pointer(config, path):
    value = config
    for token in pointer_tokens(path):
        if isinstance(value, list):
            if not token.isascii() or not token.isdigit() or str(int(token)) != token:
                raise ValueError(f"Invalid array index in {path}")
            value = value[int(token)]
        else:
            if not isinstance(value, dict):
                raise ValueError(f"Cannot descend into scalar field in {path}")
            value = value[token]
    return value


def same_structure(left, right):
    """Compare JSON values exactly, with booleans distinct from numeric 0/1."""
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same_structure(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(map(same_structure, left, right))
    return left == right and isinstance(left, bool) == isinstance(right, bool)


RUN_SCHEMA = "zm-neuron-run/1"
FOLLOWUP_REQUEST = "ZM_NEURON_FOLLOWUP_REQUEST"
MODULE_OUTPUT_CONTRACT = "run_csv/1"


def check_run_parameters(config, parameters):
    """Match selected config fields or JSON pointers, preserving boolean types."""
    def matches(actual, expected):
        if isinstance(expected, dict):
            return isinstance(actual, dict) and all(k in actual and matches(actual[k], v) for k, v in expected.items())
        if isinstance(expected, list):
            return isinstance(actual, list) and len(actual) == len(expected) and all(map(matches, actual, expected))
        return actual == expected and isinstance(actual, bool) == isinstance(expected, bool)

    for key, expected in parameters.items():
        actual = config
        tokens = [key] if not key.startswith("/") else pointer_tokens(key)
        for token in tokens:
            if isinstance(actual, list):
                require(token.isascii() and token.isdigit() and str(int(token)) == token and int(token) < len(actual),
                        "Missing planned array element: " + key)
                actual = actual[int(token)]
            else:
                require(isinstance(actual, dict) and token in actual, "Missing planned parameter: " + key)
                actual = actual[token]
        require(matches(actual, expected), "Resolved configuration differs from planned parameter: " + key)


def _check_override(old, new, field):
    if old is None:
        return  # A deliberately unset optional field carries no type information.
    if isinstance(old, list) and isinstance(new, list):
        for index, (previous, replacement) in enumerate(zip(old, new)):
            _check_override(previous, replacement, f"{field}/{index}")
        return
    if isinstance(old, dict) and isinstance(new, dict):
        require(old.keys() == new.keys(), f"Override structure mismatch: {field}")
        for key in old:
            _check_override(old[key], new[key], f"{field}/{key}")
        return
    require(type(old) is type(new) or finite(old) and finite(new), f"Override structure mismatch: {field}")


def resolve_config(base, overrides):
    """Merge explicit overrides without mutating base; reject misspelled/new keys.

    Arrays are replaced as a whole. Add new model fields to the base configuration,
    not to command-line overrides. Units and biological validity remain project checks.
    """
    require(isinstance(base, dict) and isinstance(overrides, dict), "Configurations must be objects")
    result = copy.deepcopy(base)
    for key, value in overrides.items():
        require(key in base, f"Unknown override key: {key}")
        if isinstance(value, dict) and isinstance(base[key], dict):
            result[key] = resolve_config(base[key], value)
        else:
            _check_override(base[key], value, key)
            result[key] = copy.deepcopy(value)
    json.dumps(result, allow_nan=False)
    return result


def exact_steps(duration, dt):
    """Convert a nonnegative duration to ticks, rejecting unsupported grids."""
    require(finite(duration) and finite(dt) and duration >= 0 and dt > 0, "Invalid duration or time step")
    ratio = duration / dt
    require(math.isfinite(ratio), "Time grid exceeds numeric range")
    count = round(ratio)
    # Compare in ticks. An absolute tolerance in physical units loses small pulses.
    require((duration == 0 or count > 0) and abs(count - ratio) <= min(4 * math.ulp(ratio), 0.125),
            f"Duration {duration} is not representable on time step {dt}")
    return count


def _relative(root, path):
    return path.resolve().relative_to(Path(root).resolve()).as_posix()


def publish_bytes(path, payload, *, replace=False, expected=None):
    """Publish a complete local file. New documents must not overwrite an existing file."""
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".record-", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
        if replace:
            if expected is not None:
                require(fingerprint(path) == expected, f"File changed before update: {path.name}")
            os.replace(temporary, path)
        elif os.name == "nt":
            # Windows rename refuses an existing destination.
            os.rename(temporary, path)
        else:
            # POSIX rename replaces existing files. Link only to an unused name.
            os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")


def _atomic_json(path, value, *, replace=False, expected=None):
    publish_bytes(path, json_bytes(value), replace=replace, expected=expected)


def _command(value):
    require(isinstance(value, list) and value and all(isinstance(x, str) for x in value) and value[0].strip(),
            "Command must be a nonempty argument list")


def _run_time(record, field):
    value = record.get(field)
    require(isinstance(value, str), f"Missing run time: {field}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"Invalid run time: {field}") from error
    require(parsed.tzinfo is not None, f"Run time lacks a timezone: {field}")
    return parsed


def _output_paths(root, path, record, refs):
    """Apply the same restrictions before recording outputs and when reopening a run."""
    require(not isinstance(refs, (str, bytes)), "Run outputs must be a collection of file references")
    protected = {path, local(root, record["config_ref"])}
    protected.update(local(root, ref) for ref in record["source_archive"].values())
    protected.update(local(root, ref) for ref in record["input_sha256"])
    seen = set()
    for ref in refs:
        output = local(root, ref)
        require(output.is_relative_to(path.parent) and output not in protected,
                "Result must be a new output inside this run, not configuration/source/record or input")
        info = output.stat()
        identity = (info.st_dev, info.st_ino) if info.st_ino else output
        require(identity not in seen, f"Duplicate output file: {ref}")
        if info.st_nlink > 1:
            require(not any(output.samefile(other) for other in protected), f"Output aliases an input or record: {ref}")
        seen.add(identity)
        yield ref, output


def _check_formal_requirements(root, plan, saved):
    """Compare the fields frozen by capture_review without importing the skill."""
    require(isinstance(saved.get("final_plan"), dict) and saved["final_plan"].get("status") == "passed",
            "Formal simulation needs passed final_plan acceptance definitions before computation")
    module_output_rules(plan)
    frozen = saved.get("scope", {}).get("requirements")
    current = plan.get("requirements")
    require(isinstance(frozen, dict) and frozen and isinstance(current, list),
            "Missing frozen or current formal requirements")
    fields = ("id", "description", "source_kind", "source_ref", "acceptance")

    def required_rows(rows):
        result = {}
        seen = set()
        for row in rows:
            require(isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip()
                    and row["id"] not in seen and type(row.get("required", True)) is bool,
                    "Invalid or duplicate formal requirement")
            seen.add(row["id"])
            if row.get("required", True):
                require(row.get("acceptance"), "Missing acceptance for required item: " + row["id"])
                keys = set(fields).union(frozen.get(row["id"], {})) - {"required"}
                result[row["id"]] = {key: row[key] for key in keys if key in row}
        return result

    original = required_rows(frozen.values())
    actual = required_rows(current)
    require(original and json.dumps(actual, sort_keys=True) == json.dumps(original, sort_keys=True),
            "Required items or acceptance differ from the captured plan; review the changes before a formal run")
    if saved["scope"].get("calibration_evidence") == "biological":
        require(plan["review"].get("calibration_evidence", "biological") == "biological"
                and "calibration" in plan["review"]["required_axes"],
                "正式运行须保留事前约定的生物实测校准要求")
    if "scientific_checks" in saved["scope"]:
        frozen_checks = {k: row for k, row in saved["scope"]["scientific_checks"].items() if row.get("required")}
        checks = [row for row in plan["review"].get("scientific_checks", []) if row.get("required")]
        current_checks = {row["id"]: row for row in checks}
        require(len(current_checks) == len(checks) and
                json.dumps(frozen_checks, sort_keys=True) == json.dumps(current_checks, sort_keys=True),
                "Required scientific checks differ from the captured standards before formal simulation")
    if "criteria" in saved:
        def required_targets(rows):
            require(isinstance(rows, list), "Expected a list of frozen comparison targets")
            result = {}
            for row in rows:
                if row.get("required", True):
                    require(isinstance(row.get("id"), str) and row["id"] not in result, "Missing or duplicate target ID")
                    result[row["id"]] = row
            return result

        criteria = {}
        for ref in plan["review"].get("criteria_refs", []):
            value = parse_json(local(root, ref).read_text(encoding="utf-8-sig"))
            rows = required_targets(value["targets"] if isinstance(value, dict) else value)
            if rows:
                criteria[ref] = rows
        frozen_targets = {ref: rows for ref, targets in saved["criteria"].items() if (rows := required_targets(targets))}
        require(json.dumps(criteria, sort_keys=True) == json.dumps(frozen_targets, sort_keys=True),
                "Required comparison targets differ from the captured standards before formal simulation")
    if saved.get("requirement_sources"):
        checked_files(root, saved["requirement_sources"], "captured requirement sources")
    if saved.get("dataset_files"):
        checked_files(root, saved["dataset_files"], "observations registered before simulation")
    if saved.get("datasets"):
        current_data = plan["review"].get("datasets")
        require(isinstance(current_data, list) and all(isinstance(row, dict) for row in current_data),
                "Missing original observation assignments")
        registry = {row.get("id"): row for row in current_data}
        require(len(registry) == len(current_data), "Duplicate observation assignments")
        for row in saved["datasets"]:
            key = row["id"]
            require(key in registry, f"Missing registered dataset: {key}")
            if row.get("available") is not True:
                continue
            for field in ("source_id", "source_ref", "files", "kind", "observation_ids", "role",
                          "used_for_selection", "comparable", "conditions", "available"):
                require(same_structure(row.get(field), registry[key].get(field)),
                        f"Data source or role changed before formal simulation: {key}.{field}")
    for field in ("model_components", "independent_goal", "independent_evidence", "simulation_budget"):
        default = {"model_components": ["baseline"], "independent_goal": "require_support",
                   "independent_evidence": "biological"}.get(field)
        if field in saved["scope"]:
            require(same_structure(plan["review"].get(field, default), saved["scope"][field]),
                    f"Original simulation scope changed: {field}")


def circuit_design(root, plan):
    """Preserve the declared tests, excluding run-specific output locations.

    The same constraints can be applied to several authorized configurations.
    Paths of the actual exports are verified against each execution separately.
    """
    files = plan.get("files", {})
    path = files.get("network") if isinstance(files, dict) else None
    if not path:
        return None
    require(isinstance(path, str) and (root / path).resolve().is_relative_to(root),
            "A network specification must be local to the project")
    design = {"network": path}
    if not (root / path).exists():
        return design
    spec = read(local(root, path))
    require(isinstance(spec, dict) and isinstance(spec.get("cells"), dict),
            "Declare the exported cells and population sizes in the circuit specification")
    for section, outputs in (("cells", ("path",)), ("connections", ("path",)),
                             ("stimulus", ("run_id", "records")),
                             ("synapse_replay", ("run_id", "spikes", "traces")),
                             ("membrane_balance", ("run_id", "records")),
                             ("solver_accuracy", ("runs",))):
        if section in spec:
            row = spec[section]
            require(isinstance(row, dict), f"Circuit section must be an object: {section}")
            design[section] = {k: v for k, v in row.items() if k not in outputs}
            if section == "solver_accuracy" and "runs" in row:
                require(isinstance(row["runs"], list), "求解比较须登记各档运行")
                design["solver_run_count"] = len(row["runs"])
    return design


def check_circuit_design(root, plan, saved):
    original = saved.get("circuit_design")
    if original is None:
        return
    declared = circuit_design(root, plan)
    # A plan may name the future export specification before it is produced.
    # When its rules already existed, a later run cannot silently discard them.
    require(declared is not None and all(
        key in declared and same_structure(declared[key], value) for key, value in original.items()),
        "当前网络的组成、连接、刺激或数值误差判据与登记方案不一致。请保留原要求并在新一轮说明变更。")


def check_captured_design(plan, saved, full_model):
    """Keep the original questions and choices; a pending minor decision may gain an answer."""
    current = plan.get("review", {}).get("study_design")
    if "task_schema_version" not in saved and plan.get("schema_version") != 2 and current is None:
        return
    require(same_structure(saved.get("task_schema_version"), plan.get("schema_version")), "研究设计版本已改变，请按新一轮设计登记")
    if not full_model and saved.get("study_design_status") != "ready":
        return
    original = saved.get("study_design")
    message = "已登记的科学选模、比较或科学提问与原设计不符，请核实变更依据，并在正式运行前保存本轮设计记录"
    require(saved.get("study_design_status") == "ready" and isinstance(original, dict) and isinstance(current, dict), message)
    require(same_structure({k: v for k, v in current.items() if k != "decisions"},
                           {k: v for k, v in original.items() if k != "decisions"}), message)
    before = original.get("decisions", [])
    after = current.get("decisions")
    require(isinstance(after, list) and len(after) == len(before) and all(isinstance(r, dict) for r in after), message)
    by_id = {r.get("id"): r for r in after}
    require(len(by_id) == len(after), message)
    for row in before:
        updated = by_id.get(row["id"])
        require(isinstance(updated, dict), message)
        if row.get("answer") and row.get("source_ref"):
            require(same_structure(updated, row), message)
        else:
            require(same_structure({k: v for k, v in row.items() if k not in {"answer", "source_ref"}},
                                   {k: v for k, v in updated.items() if k not in {"answer", "source_ref"}}), message)


def _pre_run_review(root, model_version, stage):
    """Bind new-protocol runs to requirements saved before computation.

    Historical projects and standalone component tools remain readable. This
    checks recorded preparation, not whether an agent read or understood it.
    """
    plan_path = root / "docs/task_plan.json"
    if not plan_path.is_file():
        return None
    plan_path = local(root, "docs/task_plan.json")
    plan_digest = fingerprint(plan_path)
    plan = read(plan_path)
    if "schema_version" in plan:
        require(type(plan["schema_version"]) is int and plan["schema_version"] in (1, 2), "Unsupported plan schema")
    if plan.get("schema_version") == 2:
        require(plan.get("review_contract") == "zm-neuron-review/2", "新版计划须保留研究复核约定")
    if plan.get("review_contract") != "zm-neuron-review/2":
        return None
    review = plan.get("review", {})
    if stage in {"research", "diagnostic"}:
        # The stage remains in run.json even when the formal plan does not yet exist.
        return None
    require(plan.get("model_version") == model_version,
            "Run version differs from the current task plan; resolve the adopted model first")
    full_model = (review.get("final_model_requested") is True or
                  review.get("delivery_profile", "full_model") == "full_model" and plan.get("mode") in {"build", "modify"})
    if not full_model and review.get("delivery_profile") == "scoped" and not plan.get("current_model"):
        if stage == "simulation" and review.get("baseline_ref") and review.get("baseline_sha256"):
            saved = read(local(root, review["baseline_ref"]))
            require(not saved.get("scope", {}).get("full_model") and "final_plan" not in saved,
                    "A captured full model cannot start a formal simulation under a scoped task without a model")
        return None
    require(isinstance(plan.get("current_model"), dict) and plan["current_model"].get("name"),
            "Identify the current neuron/model before starting computation")
    require(isinstance(review.get("scientific_checks"), list) and bool(review["scientific_checks"]),
            "Declare applicable scientific comparisons and assumptions before computation")
    capture = local(root, review.get("baseline_ref"))
    require(fingerprint(capture) == review.get("baseline_sha256"),
            "Save and check current requirements before starting the run")
    saved = read(capture)
    check_captured_design(plan, saved, full_model)
    check_circuit_design(root, plan, saved)
    require(saved.get("review_contract") == "zm-neuron-review/2" and saved.get("plan_id") == plan.get("plan_id"),
            "Run requirements belong to another plan or review version")
    captured = datetime.fromisoformat(saved["captured_at_utc"])
    require(captured.tzinfo is not None and captured <= datetime.now(timezone.utc),
            "Requirements capture must precede computation")
    if stage == "simulation":
        require(same_structure(saved.get("scope", {}).get("simulation_budget"), review.get("simulation_budget")),
                "Original simulation scope changed: simulation_budget")
    if stage == "simulation" and (full_model or saved.get("scope", {}).get("full_model") or "final_plan" in saved):
        _check_formal_requirements(root, plan, saved)
    context = dict(plan_ref="docs/task_plan.json", plan_id=plan["plan_id"],
                   model_version=model_version, plan_sha256=plan_digest,
                   requirements_ref=_relative(root, capture), requirements_sha256=review["baseline_sha256"],
                   scientific_checks=copy.deepcopy(review["scientific_checks"]))
    previous = saved.get("previous_analysis")
    if previous:
        previous_path = local(root, previous["ref"])
        require(fingerprint(previous_path) == previous["sha256"], "Previous analysis changed before computation")
        decision = read(previous_path).get("completion_review", {}).get("decision", {})
        if decision.get("action") == "continue" and decision.get("correction_ref"):
            refs = [decision["correction_ref"]] + [row["rationale_ref"] for row in decision.get("next_batch", [])]
            context["correction_sha256"] = {ref: fingerprint(local(root, ref)) for ref in refs}
    require(fingerprint(plan_path) == plan_digest and fingerprint(capture) == review["baseline_sha256"],
            "Plan or captured requirements changed before computation")
    return context


def counts_calls(unit):
    """Only explicit call counts can be compared with the number of run records."""
    return isinstance(unit, str) and " ".join(unit.split()).casefold() in {
        "simulator calls", "simulator call", "simulation calls", "simulation call", "仿真次数", "模拟次数", "仿真调用次数", "模拟调用次数"}


def round_records(root, digest):
    """Find runs bound to this exact capture, including attempts omitted from a summary."""
    records = {}
    for path in root.rglob("run.json"):
        try:
            if not path.resolve().is_relative_to(root):
                continue
            run = read(path)
        except (ValueError, OSError):
            continue  # A different project's legacy record does not consume this allowance.
        context = run.get("review_context") or {}
        binding = run.get("round_followup") or {}
        if not (isinstance(context, dict) and context.get("requirements_sha256") == digest
                or isinstance(binding, dict) and binding.get("baseline_sha256") == digest):
            continue
        key = run.get("run_id")
        require(isinstance(key, str) and key.strip() and key not in records,
                f"Missing or duplicate run identity for this round: {path.relative_to(root)}")
        records[key] = (path.relative_to(root).as_posix(), run)
    return records


def remaining_calls(saved, records):
    allowance = saved.get("scope", {}).get("simulation_budget")
    if not allowance or not counts_calls(allowance["unit"]):
        return None
    previous = saved.get("previous_analysis") or {}
    spent = previous.get("consumed", 0)
    require(not previous.get("unit") or counts_calls(previous["unit"]), "Incomparable previous budget unit")
    limit = allowance.get("limit")
    require(type(limit) is int and limit >= 0 and type(spent) is int and spent >= 0, "Invalid simulation budget")
    return limit - spent - sum(run.get("stage") == "simulation" for _, run in records.values())


@contextmanager
def _simulation_admission(root, context):
    """Serialize only the short interval between counting and saving a reservation."""
    if not context:
        yield
        return
    capture = local(root, context["requirements_ref"])
    saved = read(capture)
    if remaining_calls(saved, {}) is None:
        yield
        return
    digest = context["requirements_sha256"]
    lock = root / f".simulation-{digest}.lock"
    deadline = time.monotonic() + 10
    while True:
        try:
            handle = lock.open("x", encoding="utf-8")
            break
        except FileExistsError:
            require(time.monotonic() < deadline, f"Simulation budget is being updated; check {lock.name}")
            time.sleep(0.025)
    try:
        with handle:
            handle.write(str(os.getpid()))
        require(fingerprint(capture) == digest and fingerprint(local(root, context["plan_ref"])) == context["plan_sha256"],
                "Plan or captured requirements changed before computation")
        require(remaining_calls(saved, round_records(root, digest)) > 0, "Simulation budget exhausted")
        yield
    finally:
        lock.unlink()


def begin_run(root, output, *, config, stage, model_version, code_refs,
              command, environment, input_refs=(), parents=(), working_directory=None,
              source_store="results/source_versions"):
    """Create a new directory and freeze the resolved configuration and source bytes.

    Read the returned record's config_ref to instantiate the model. Each backend
    must still ensure these are its actual inputs; this helper does not run it.
    Completed stages are immutable. Identical source sets share one project-local
    version archive; pass source_store=None for a self-contained per-run copy.
    Export shared archives with the runs that reference them. Use a new record for
    changed conditions or reanalysis, even when a parent has the same name.
    """
    root = Path(root).resolve()
    destination = (root / output).resolve()
    require(root.is_dir() and destination != root and destination.is_relative_to(root), "Invalid output directory")
    require(not destination.exists(), "Output already exists; choose a new run directory")
    require(isinstance(config, dict), "Resolved configuration must be an object")
    json.dumps(config, allow_nan=False)
    require(all(isinstance(x, str) and x.strip() for x in (stage, model_version)), "Missing stage or model version")
    _command(command)
    require(isinstance(environment, dict) and bool(environment), "Record actual runtime dependency versions")
    json.dumps(environment, allow_nan=False)
    actual_cwd = Path.cwd() if working_directory is None else Path(working_directory).resolve()
    require(actual_cwd.is_dir(), "Actual working directory does not exist")
    sources = {path.relative_to(root).as_posix(): path.read_bytes() for path in (local(root, ref) for ref in code_refs)}
    require(bool(sources), "Record the actual source files, including local dependencies")
    inputs = {path.relative_to(root).as_posix(): fingerprint(path) for path in (local(root, ref) for ref in input_refs)}
    parent_info = []
    for reference in parents:
        record = verify_run(root, reference)
        parent_path = local(root, reference)
        parent_info.append(dict(record=parent_path.relative_to(root).as_posix(), run_id=record["run_id"],
                                sha256=fingerprint(parent_path)))
    require(len({p["run_id"] for p in parent_info}) == len(parent_info), "Duplicate parent run identity")
    review_context = _pre_run_review(root, model_version, stage)
    requested = os.environ.get(FOLLOWUP_REQUEST)
    if requested:
        slot = parse_json(requested)
        require(Path(slot["project"]) == root and fingerprint(local(root, slot["baseline_ref"])) == slot["baseline_sha256"]
                and (review_context is None or review_context["requirements_sha256"] == slot["baseline_sha256"])
                and model_version == slot["model_version"] and stage in slot["stages"]
                and (destination / "run.json") == (root / slot["run_ref"]).resolve(),
                "Actual project, output, stage or preparation differs from the requested follow-up")
        check_run_parameters(config, slot["parameters"])
    with _simulation_admission(root, review_context if stage == "simulation" else None):
        archives = {}
        hashes = {reference: hashlib.sha256(payload).hexdigest() for reference, payload in sources.items()}
        bundle_id = hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        archive_base = destination / "source" if source_store is None else (root / source_store / bundle_id).resolve()
        require(archive_base.is_relative_to(root) and archive_base != root, "Invalid source store")
        require(source_store is None or not archive_base.is_relative_to(destination), "Shared source store overlaps run directory")
        if source_store is None:
            destination.mkdir(parents=True, exist_ok=False)
        for reference, payload in sources.items():
            archived = (archive_base / reference).resolve()
            require(archived.is_relative_to(archive_base) and archived.is_relative_to(root), "Source archive outside project")
            archived.parent.mkdir(parents=True, exist_ok=True)
            if archived.exists():
                require(archived.is_file() and archived.read_bytes() == payload, "Stored source version was altered")
            else:
                # Equal bundles may be archived by separate workers. Publish whole
                # files atomically so another run cannot read a half-written source.
                try:
                    publish_bytes(archived, payload)
                except FileExistsError:
                    require(archived.is_file() and archived.read_bytes() == payload, "Stored source version was altered")
            archives[reference] = _relative(root, archived)
        if source_store is not None:
            destination.mkdir(parents=True, exist_ok=False)
        config_path = destination / "resolved_config.json"
        _atomic_json(config_path, config)
        record = dict(record_schema=RUN_SCHEMA, run_id=uuid.uuid4().hex, status="partial", stage=stage,
                      model_version=model_version, started_at_utc=datetime.now(timezone.utc).isoformat(),
                      command=command, working_directory=str(actual_cwd), environment=environment,
                      config_ref=_relative(root, config_path), config_sha256=fingerprint(config_path),
                      code_sha256=hashes, source_archive=archives, input_sha256=inputs,
                      parents=parent_info, output_sha256={})
        if review_context is not None:
            record["review_context"] = review_context
        if requested:
            record["round_followup"] = {k: slot[k] for k in ("baseline_sha256", "previous_analysis_sha256", "batch_index")}
        path = destination / "run.json"
        _atomic_json(path, record)
        return _relative(root, path)


def verify_run(root, reference, *, require_completed=True, check_current_code=False, _seen=None):
    """Verify stored inputs, source copies, outputs and parent identities.

    Historical results may use archived code after the working code changes.
    At finalization check_current_code also detects edits during the computation.
    This establishes file consistency, not scientific validity or execution truth.
    """
    path = local(root, reference)
    seen = set() if _seen is None else set(_seen)
    require(path not in seen, "Cyclic parent run records")
    seen.add(path)
    record = read(path)
    require(record.get("record_schema") == RUN_SCHEMA, "Run lacks resolved provenance contract")
    for field in ("run_id", "stage", "model_version", "started_at_utc", "working_directory"):
        require(isinstance(record.get(field), str) and record[field].strip(), f"Missing run {field}")
    started = _run_time(record, "started_at_utc")
    require(started <= datetime.now(timezone.utc), "Run start is in the future")
    if "review_context" in record:
        context = record["review_context"]
        require(isinstance(context, dict) and context.get("model_version") == record["model_version"],
                "Run preparation uses another model version")
        capture = local(root, context.get("requirements_ref"))
        require(fingerprint(capture) == context.get("requirements_sha256"), "Run requirements changed after computation")
        saved = read(capture)
        require(saved.get("plan_id") == context.get("plan_id"), "Run preparation uses another task")
        captured = _run_time(saved, "captured_at_utc")
        require(captured <= started,
                "Requirements were captured after computation; do not claim a prior review")
    require(record.get("status") in ("partial", "failed", "completed"), "Invalid run status")
    if require_completed:
        require(record["status"] == "completed", f"Unfinished parent/run: {reference}")
    _command(record.get("command"))
    require(isinstance(record.get("environment"), dict) and bool(record["environment"]), "Missing runtime environment")
    config = local(root, record.get("config_ref"))
    require(config.parent == path.parent and config != path, "Resolved configuration is outside its run")
    require(fingerprint(config) == record.get("config_sha256"), "Resolved configuration changed")
    json.dumps(read(config), allow_nan=False)
    codes, archives = record.get("code_sha256"), record.get("source_archive")
    require(isinstance(codes, dict) and bool(codes) and isinstance(archives, dict)
            and set(codes) == set(archives), "Missing recoverable source files")
    for source, digest in codes.items():
        require(fingerprint(local(root, archives[source])) == digest, f"Archived source changed: {source}")
    if check_current_code:
        checked_files(root, codes, "executed source files")
    inputs = record.get("input_sha256")
    require(isinstance(inputs, dict), "Missing input provenance")
    if inputs:
        checked_files(root, inputs, "run inputs")
    parents = record.get("parents")
    require(isinstance(parents, list), "Missing parent provenance")
    parent_ids = set()
    for parent in parents:
        require(isinstance(parent, dict), "Invalid parent record")
        parent_path = local(root, parent.get("record"))
        require(fingerprint(parent_path) == parent.get("sha256"), "Parent record changed")
        prior = verify_run(root, parent["record"], _seen=seen)
        require(prior["run_id"] == parent.get("run_id") and prior["run_id"] not in parent_ids
                and prior["run_id"] != record["run_id"],
                "Parent identity mismatch or duplicate")
        require(_run_time(prior, "completed_at_utc") <= started, "Run started before its parent finished")
        parent_ids.add(prior["run_id"])
    if record["status"] == "completed":
        require(started <= _run_time(record, "completed_at_utc") <= datetime.now(timezone.utc),
                "Completion time is before the run started or in the future")
        outputs = record.get("output_sha256")
        require(isinstance(outputs, dict) and outputs, "Missing completed run outputs")
        for ref, output in _output_paths(root, path, record, outputs):
            require(fingerprint(output) == outputs[ref], f"Changed artifact in completed run outputs: {ref}; rerun the affected check")
    return record


def finish_run(root, reference, output_refs):
    """Finalize only after actual computation/checks succeed; never replace a completed run."""
    path = local(root, reference)
    lock = path.with_name("." + path.name + ".finishing")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as error:
        raise ValueError("Run finalization already in progress; check the active writer before retrying") from error
    try:
        original = fingerprint(path)
        record = verify_run(root, reference, require_completed=False, check_current_code=True)
        require(record.get("status") == "partial", "Run is not pending; preserve the completed/failed record")
        outputs = {_relative(root, output): fingerprint(output)
                   for _, output in _output_paths(root, path, record, output_refs)}
        require(bool(outputs), "Cannot complete a run without actual outputs")
        record.update(status="completed", output_sha256=outputs,
                      completed_at_utc=datetime.now(timezone.utc).isoformat())
        require(fingerprint(path) == original, "Run record changed during finalization")
        _atomic_json(path, record, replace=True, expected=original)
        return record
    finally:
        lock.unlink(missing_ok=True)


def metric_passes(metric):
    require(isinstance(metric, dict), "Check metric must be an object")
    for field in ("name", "unit"):
        require(isinstance(metric.get(field), str) and metric[field].strip(), f"Missing metric {field}")
    actual = metric.get("actual")
    require(not ("bounds" in metric and "expected" in metric), "Conflicting check metric criteria")
    if "bounds" in metric:
        bounds = metric["bounds"]
        require(isinstance(bounds, list) and len(bounds) == 2 and all(finite(x) for x in bounds)
                and bounds[0] <= bounds[1] and finite(actual), "Invalid numeric bounds or actual value")
        return bounds[0] <= actual <= bounds[1]
    require("expected" in metric, "Missing metric expected value")
    expected = metric["expected"]
    if isinstance(expected, bool):
        return type(actual) is bool and actual == expected
    require(finite(actual) and finite(expected), "Metric values must be finite numbers or booleans")
    rtol, atol = metric.get("rtol", 1e-9), metric.get("atol", 0.0)
    require(finite(rtol) and finite(atol) and min(rtol, atol) >= 0, "Invalid metric tolerance")
    return math.isclose(actual, expected, rel_tol=rtol, abs_tol=atol)


def module_output_rules(plan):
    """Index the prespecified implementation measurements for the main research claims."""
    review = plan.get("review", {})
    contract = (review.get("study_design") or {}).get("module_output_contract")
    full = (review.get("final_model_requested") is True or
            review.get("delivery_profile", "full_model") == "full_model" and plan.get("mode") in {"build", "modify"})
    if contract is None or not full:
        return None
    require(contract == MODULE_OUTPUT_CONTRACT, "未知的关键模块输出复算约定")
    rules, needed = {}, set()
    for requirement in plan["requirements"]:
        require(isinstance(requirement, dict), "任务要求须为带编号的记录")
        if not requirement.get("required", True):
            continue
        acceptance = requirement.get("acceptance") or {}
        require(isinstance(acceptance, dict), "任务要求的接受依据须为结构化记录")
        modules = requirement.get("module_ids", [])
        require(isinstance(modules, list) and all(isinstance(m, str) and m.strip() for m in modules),
                "关键模块须引用任务表中已登记的 module_ids")
        if acceptance.get("purpose") in {"fit", "prediction", "mechanism", "observation"}:
            require(modules, f"{requirement['id']} 的主要模型读数尚未关联实际计算模块")
            needed.update(modules)
        definitions = acceptance.get("module_metrics", [])
        require(isinstance(definitions, list), "acceptance.module_metrics 须列出实际需要的读数")
        for rule in definitions:
            require(isinstance(rule, dict) and rule.get("module_id") in modules,
                    f"{requirement['id']} 的输出读数须对应本项已关联的模块")
            name = rule.get("name")
            require(isinstance(name, str) and name.strip() and name not in rules, f"模块读数名称缺失或重复 {name}")
            _module_metric_definition(rule)
            rules[name] = rule
    missing = needed - {row["module_id"] for row in rules.values()}
    require(not missing, "尚无运行前定义的实际输出读数：" + "、".join(sorted(missing)))
    return rules


def _module_metric_definition(rule):
    require(rule.keys() <= {"module_id", "name", "unit", "source", "expected", "bounds", "atol", "rtol"}
            and isinstance(rule.get("unit"), str) and rule["unit"].strip(), "模块读数须注明单位及实际采用的判据")
    source = rule.get("source")
    require(isinstance(source, dict) and source.keys() <= {"run_ref", "file", "column", "column_unit", "where", "operation"},
            "模块读数来源须为运行输出中的表、列、条件和取数方式")
    ref = source.get("file")
    require(isinstance(ref, str) and ref == PurePosixPath(ref).as_posix() and not PureWindowsPath(ref).anchor
            and ".." not in PurePosixPath(ref).parts and not any(c in ref for c in "\\:*?#[]")
            and PurePosixPath(ref).suffix.lower() == ".csv", "模块读数 file 须为运行目录内的具体 CSV 相对路径")
    if "run_ref" in source:
        require(isinstance(source["run_ref"], str) and source["run_ref"].strip(), "模块读数 run_ref 须标明预定运行")
    where = source.get("where", {})
    require(isinstance(where, dict) and all(isinstance(k, str) and k.strip() and
            (isinstance(v, str) and v.strip() or finite(v)) for k, v in where.items()), "模块读数筛选列或条件值无效")
    operation = source.get("operation")
    require(isinstance(source.get("column"), str) and source["column"].strip() and operation in
            {"first", "mean", "sum", "median", "min", "max", "zero_fraction", "count", "distinct_count"},
            "模块读数须指定可复算的数据列与计算方式")
    fractions = {"1", "fraction", "proportion", "dimensionless", "unitless"}
    if operation in {"count", "distinct_count"}:
        require(rule["unit"] in {"1", "count", "counts", "rows", "cells", "events", "spikes", "connections"},
                "计数读数须采用计数单位")
    elif operation == "zero_fraction":
        require(rule["unit"] in fractions, "零值比例须为无量纲结果")
    else:
        require(source.get("column_unit") == rule["unit"], "运行输出列单位与预定模块读数单位须一致")
    require(("expected" in rule) != ("bounds" in rule), "模块读数须事前指定唯一目标值或接受区间")
    if "bounds" in rule:
        require(not ({"atol", "rtol"} & rule.keys()), "区间判据不另加未使用的容差")
        bounds = rule["bounds"]
        require(isinstance(bounds, list) and len(bounds) == 2 and all(finite(v) for v in bounds)
                and bounds[0] <= bounds[1], "模块读数须使用有限有序的接受区间")
    else:
        require(finite(rule["expected"]) and all(finite(rule[k]) and rule[k] >= 0 for k in ("rtol", "atol") if k in rule),
                "模块读数须使用有限的预期值和非负容差")


def _module_output_value(path, source):
    column, operation, where = source["column"], source["operation"], source.get("where", {})
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        header = reader.fieldnames or []
        require(len(header) == len(set(header)) and {column, *where} <= set(header), f"模块输出缺列或列名重复：{path.name}")

        def readings():
            for row in reader:
                require(None not in row and None not in row.values(), f"模块输出 CSV 行缺失或多出字段：{path.name}")
                if all(row[key] == str(value) for key, value in where.items()):
                    require(row[column].strip(), f"模块输出存在空读数：{column}")
                    yield row[column]

        rows = readings()
        if operation in {"count", "distinct_count"}:
            count = len(set(rows)) if operation == "distinct_count" else sum(1 for _ in rows)
            # An unfiltered recorded event file may be empty. A missing arm cannot establish a zero.
            require(count or not where, "模块计数的条件没有匹配行，请核对该条件是否实际记录")
            return count

        def numbers():
            for cell in rows:
                value = float(cell)
                require(math.isfinite(value), f"模块读数不是有限值：{column}")
                yield value

        values = numbers()
        first = next(values, None)
        require(first is not None, f"模块读数没有符合条件的数据：{column}")
        if operation == "first":
            require(next(values, None) is None, "模块单值读数须恰好匹配一行")
            return first
        values = chain([first], values)
        if operation == "zero_fraction":
            return statistics.mean(v == 0 for v in values)
        result = {"mean": statistics.mean, "sum": math.fsum, "median": statistics.median, "min": min, "max": max}[operation](values)
        require(finite(result), f"模块统计量超出数值范围：{column}")
        return result


def _recompute_module_metrics(root, record, run, data, observed):
    context = run.get("review_context")
    if not context:
        return
    captured = read(local(root, context["requirements_ref"]))
    if (captured.get("study_design") or {}).get("module_output_contract") != MODULE_OUTPUT_CONTRACT:
        return
    scope = captured.get("scope", {})
    if not scope.get("full_model"):
        return
    # Only the acceptance object is frozen in the requirements. Module/file links may evolve during construction.
    frozen = {rule["name"]: rule for row in scope["requirements"].values() if row.get("required", True)
              for rule in (row.get("acceptance") or {}).get("module_metrics", [])}
    seen = set()
    for metric in record["metrics"]:
        name = metric["name"]
        if name not in frozen:
            continue
        rule = frozen[name]
        _module_metric_definition(rule)
        require(name not in seen and rule["module_id"] in record["module_ids"],
                f"事前模块读数重复或被用于其他模块：{name}")
        seen.add(name)
        require(record["model_version"] == run["model_version"], f"{name} 检查与实际运行的模型版本不同")
        if record["config_sha256"] != run["config_sha256"]:
            require(run["stage"] == "analysis" and any(read(local(root, parent["record"]))["config_sha256"]
                    == record["config_sha256"] for parent in run["parents"]),
                    f"{name} 的检查配置与实际运行配置不符")
        source = rule["source"]
        record_path = local(root, record["run_ref"])
        if "run_ref" in source:
            require(local(root, source["run_ref"]) == record_path, f"{name} 不属于事前指定的运行")
        path = (record_path.parent / source["file"]).resolve()
        ref = _relative(root, path)
        require(path.is_relative_to(record_path.parent) and ref in run["output_sha256"] and path in data
                and ref not in run["input_sha256"] and ref not in run["source_archive"].values()
                and path != record_path and path != local(root, run["config_ref"]),
                f"{name} 须读取本次运行实际产生且列入检查的输出：{ref}")
        criteria = {"unit", "expected", "bounds", "atol", "rtol"}
        require({k: rule[k] for k in criteria if k in rule} == {k: metric[k] for k in criteria if k in metric},
                f"{name} 的单位、预期值、范围或容差与运行前登记不符")
        if "source" in metric:
            require(metric["source"] == source, f"{name} 的取数条件或来源与运行前登记不符")
        value = _module_output_value(path, source)
        equal = value == metric["actual"] if source["operation"] in {"count", "distinct_count"} else (
            finite(metric["actual"]) and math.isclose(value, metric["actual"], rel_tol=1e-12, abs_tol=0))
        matched = finite(metric["actual"]) and equal and metric_passes(dict(rule, actual=value))
        if observed is not None:
            observed[name] = dict(definition=rule, actual=value, recorded_actual=metric["actual"], matched=matched,
                                  unit=rule["unit"], run_ref=record["run_ref"],
                                  run_id=run["run_id"], data_ref=ref, plan_id=context["plan_id"],
                                  requirements_sha256=context["requirements_sha256"], run_code=run["code_sha256"])
        require(matched, f"{name} 与运行输出复算值或事前判据不符：{value} {rule['unit']}")


def verify_check(root, reference, *, module_id=None, step_id=None, model_version=None,
                 code_refs=(), result_refs=(), config_path=None, observed_module_metrics=None):
    record = read(local(root, reference))
    require(record.get("status") == "passed", f"Check is not passed: {reference}")
    require(type(record.get("schema_version")) is int and record["schema_version"] == 1,
            f"Unsupported check record schema: {reference}")
    for field in ("check_id", "command", "run_id", "model_version"):
        require(isinstance(record.get(field), str) and record[field].strip(), f"Missing check {field}: {reference}")
    for field in ("module_ids", "step_ids"):
        values = record.get(field)
        require(isinstance(values, list) and all(isinstance(x, str) and x.strip() for x in values),
                f"Invalid check {field}: {reference}")
    if module_id is not None:
        require(module_id in record["module_ids"], f"Check does not cover module {module_id}: {reference}")
    if step_id is not None:
        require(step_id in record["step_ids"], f"Check does not cover step {step_id}: {reference}")
    if model_version is not None:
        require(record["model_version"] == model_version, f"Check uses another model version: {reference}")
    run = read(local(root, record.get("run_ref")))
    require(run.get("run_id") == record["run_id"], f"Check/run identifier mismatch: {reference}")
    require(run.get("status") == "completed", f"Check uses unfinished run: {reference}")
    if "record_schema" in run:
        run = verify_run(root, record["run_ref"])
        require(run["model_version"] == record["model_version"] and run["run_id"] == record["run_id"],
                f"Check and execution identify different model versions or runs: {reference}")
    code = checked_files(root, record.get("code_sha256"), "check source files")
    data = checked_files(root, record.get("data_sha256"), "check result files")
    config = local(root, record.get("config_ref"))
    require(fingerprint(config) == record.get("config_sha256"), f"Changed check configuration: {reference}")
    if config_path is not None:
        current_config = local(root, str(config_path))
        require(fingerprint(current_config) == record["config_sha256"] or
                (run.get("record_schema") == RUN_SCHEMA and same_structure(read(current_config), read(config))),
                f"Check configuration differs from current task: {reference}")
    require(all(local(root, ref) in code for ref in code_refs), f"Check omits declared source files: {reference}")
    require(all(local(root, ref) in data for ref in result_refs), f"Check omits declared result files: {reference}")
    metrics = record.get("metrics")
    require(isinstance(metrics, list) and bool(metrics), f"Missing actual check metrics: {reference}")
    seen_metrics = set()
    for metric in metrics:
        require(metric_passes(metric), f"Recorded metric failed: {metric.get('name') if isinstance(metric, dict) else metric}")
        require(metric["name"] not in seen_metrics, f"Duplicate metric name in {reference}: {metric['name']}")
        seen_metrics.add(metric["name"])
    if run.get("record_schema") == RUN_SCHEMA:
        _recompute_module_metrics(root, record, run, data, observed_module_metrics)
        # A check may also include auxiliary scripts and derived tables. At
        # least one executed source and actual output must link it to this run.
        require(any(local(root, ref) in data for ref in run["output_sha256"]),
                f"Check has no measured output from its run: {reference}")
        source_checks = {local(root, ref): digest for ref, digest in record["code_sha256"].items()}
        executed = {(root / ref).resolve(): digest for ref, digest in run["code_sha256"].items()}
        common = executed.keys() & source_checks.keys()
        require(common and all(source_checks[k] == executed[k] for k in common),
                f"Check has no matching executed source or uses a changed source: {reference}")
        candidates = [run["config_ref"]]
        if run["stage"] == "analysis":
            candidates.extend(read(local(root, parent["record"]))["config_ref"] for parent in run["parents"])
        config_data = read(config)
        require(any(same_structure(config_data, read(local(root, ref))) for ref in candidates),
                f"Check configuration differs from the executed configuration: {reference}")
    return record
