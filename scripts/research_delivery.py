"""Connect claim-level checks to the formal research delivery for newly adopted plans."""
from __future__ import annotations

import argparse
import sys
import csv
import json
import math
import re
from pathlib import Path
import unicodedata

if __name__ == "__main__" and getattr(sys.flags, "safe_path", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import claim_sources
import intervention_contrasts
import reader_report
from check_records import csv_number, fingerprint, local, read, same_readout, same_structure

CONTRACT = "zm-research-delivery/1"


def _published_interval(excerpt, claim, values, fmt):
    """Match a complete mean and bounds together, allowing an intervening 95% label."""
    text = unicodedata.normalize("NFKC", excerpt)
    unit = unicodedata.normalize("NFKC", claim["unit"])
    if unit != "1" and not re.search(r"(?<![A-Za-zμ/])" + re.escape(unit) + r"(?![A-Za-z0-9_/^μ·⋅])", text):
        raise ValueError("Missing or different paired endpoint unit: " + claim["id"])
    numbers = list(re.finditer(r"(?<![\d.])[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?!\d|\.\d)", text))
    expected = [format(value, fmt) for value in values]
    for start, token in enumerate(numbers):
        if token.group().lstrip("+").lower() != expected[0]:
            continue
        rest = numbers[start + 1:]
        if rest and rest[0].group() == "95" and text[rest[0].end():].lstrip().startswith("%"):
            rest = rest[1:]
        if [n.group().lstrip("+").lower() for n in rest[:2]] == expected[1:]:
            return
    raise ValueError("Reported mean or paired 95% interval differs: " + claim["id"])


def check_published_contrasts(root, reader, claims, calculated):
    """Link the computed active-minus-zero result to the two delivered reports and paired table."""
    def compact(value):
        return " ".join(value.split()).replace("−", "-")
    md = reader_report.path_at(root, reader["markdown"]).read_text(encoding="utf-8-sig")
    html = reader_report.ReaderHTML()
    html.feed(reader_report.path_at(root, reader["html"]).read_text(encoding="utf-8-sig"))
    html.close()
    bodies = (compact(reader_report._visible(md)), compact("".join(html.texts)))
    for claim in claims:
        spec = claim["publication"]
        table = spec["pairs_table"]
        if table not in reader["tables"]:
            raise ValueError("Rebuild the paired difference table for " + claim["id"])
        subset = spec.get("where", {})
        source_rows = reader_report.as_dicts(reader_report.path_at(root, table))
        delta = calculated[claim["id"]]["contrasts"]["active_minus_zero_input"]
        pairs = {}
        for row in source_rows:
            if all(row[k] == str(v) for k, v in subset.items()):
                uid = row[spec["unit_column"]]
                if uid in pairs:
                    raise ValueError("Duplicate published pair for " + uid)
                pairs[uid] = csv_number(row[spec["difference_column"]])
        if pairs.keys() != delta["differences"].keys() or any(
            not same_readout(pairs[k], v)
            for k, v in delta["differences"].items()
        ):
            raise ValueError("Published paired differences do not match the actual runs: " + claim["id"])
        excerpt = compact(spec["report_excerpt"])
        if not excerpt or not all(excerpt in body for body in bodies):
            raise ValueError("Primary paired effect and interval must be visible in both reports: " + claim["id"])
        precision = spec["decimals"]
        if type(precision) is not int or not 0 <= precision <= 15:
            raise ValueError("Invalid precision for the primary interval")
        style = spec.get("style", "fixed")
        if style not in ("fixed", "scientific"):
            raise ValueError("Expected fixed or scientific number format")
        fmt = f".{precision}{'e' if style == 'scientific' else 'f'}"
        vals = (delta["mean"], *delta["ci95"])
        expected = [float(format(x, fmt)) for x in vals]
        threshold = claim.get("minimum_effect", 0) * (1 if claim["direction"] == "higher" else -1)
        for value, rounded in zip(vals[1:], expected[1:]):
            for cutoff in (0, threshold):
                if (value > cutoff) != (rounded > cutoff) or (value < cutoff) != (rounded < cutoff):
                    raise ValueError("Show enough precision to preserve interval interpretation")
        _published_interval(excerpt, claim, vals, fmt)


def check_plan(plan):
    review = plan["review"]
    spec = review.get("research_delivery")
    if not isinstance(spec, dict) or spec.get("contract") != CONTRACT:
        raise ValueError("Unknown or missing research delivery contract")
    comparisons = spec.get("interventions")
    if not isinstance(comparisons, list):
        raise ValueError("List the prospective primary intervention contrasts")
    ids = set()
    for item in comparisons:
        if not isinstance(item, dict) or any(
            not isinstance(item.get(k), str) or not item[k].strip()
            for k in ("id", "column", "unit", "endpoint_definition")
        ) or item["id"] in ids:
            raise ValueError("Register each result, endpoint column, definition and unit once")
        limit = item.get("minimum_effect", 0)
        if (item.get("direction") not in ("higher", "lower") or type(limit) not in (int, float)
                or not math.isfinite(limit) or limit < 0):
            raise ValueError("Predeclare a direction and nonnegative minimum effect")
        ids.add(item["id"])
    if (review.get("regulation") or {}).get("mode") == "implementation" and not ids:
        raise ValueError("Register the primary intervention result IDs before implementation")
    plots = spec.get("candidate_plot_ids", [])
    if (not isinstance(plots, list) or any(not isinstance(i, str) or not i.strip() for i in plots)
            or len(set(plots)) != len(plots)):
        raise ValueError("Declare each candidate scatter plot ID once")
    return spec


def _selection_uses(root, plan, analysis, selection_sources):
    """Use the same unit-level selection history in the standalone and project checks."""
    review = plan["review"]
    datasets = {item["id"]: item for item in review.get("datasets", [])}
    if selection_sources is None:
        from review_project import _selection_sources
        baseline = {}
        if review.get("baseline_ref"):
            path = local(root, review["baseline_ref"])
            if fingerprint(path) != review.get("baseline_sha256"):
                raise ValueError("Cannot verify the original dataset and selection records")
            baseline = read(path)
            if (baseline.get("plan_id") != plan["plan_id"]
                    or not same_structure(baseline.get("research_delivery"), review["research_delivery"])):
                raise ValueError("The registered research delivery contract changed")
        linked = "final_plan" in baseline and "previous_requirements" in baseline
        selection_sources = _selection_sources(root, review, baseline, analysis["completion_review"],
                                               datasets, include_previous=not linked)
        if linked:
            from round_followup import prior_selection_sources
            selection_sources.extend(prior_selection_sources(root, plan, baseline, analysis))
    uses = []
    for source in selection_sources:
        current = datasets.get(source["id"])
        # prior_selection_sources also returns aliases in the current registry.
        # Never attach an old cohort's units to a new cohort reusing its short ID.
        if current is None or any(source.get(key) != current.get(key) for key in ("source_id", "source_ref", "path")):
            continue
        use = {"dataset_id": source["id"]}
        if "observation_ids" in source:
            use["observation_ids"] = source["observation_ids"]
        uses.append(use)
    return uses


def _reader_figures(root, analysis, obj, delivery, candidate_plot_ids):
    registry = claim_sources.indexed(analysis["figures"], "analysis.figures")
    datasets = claim_sources.indexed(analysis.get("datasets", []), "analysis.datasets")
    roles = delivery.get("figure_roles") or {}
    overview = roles.get("model_figure")
    listed = claim_sources.indexed(obj["figures"], "reader_report.figures")
    required = {fid for part in delivery.get("parts", []) for fid in part.get("figure_ids", [])}
    required.update(fid for fid in roles.values() if fid)
    if not required <= listed.keys():
        raise ValueError("Rebuild the figures selected for the main report: " + ", ".join(sorted(required - listed.keys())))
    for fid, fig in listed.items():
        record = registry.get(fid, {})
        # Formal analysis records use files[]. Older standalone records used path.
        files = record.get("files", [record.get("path")])
        if (not isinstance(files, list) or not files or not record or
                reader_report.path_at(root, fig["path"]) not in {reader_report.path_at(root, ref) for ref in files}):
            raise ValueError("Reader figure does not match the analysis: " + fid)
        if fid == overview and fig["role"] != "overview":
            raise ValueError("The model overview does not count as a result figure")
        if fid in roles.values() and fid != overview and fig["role"] != "result":
            raise ValueError("A condition must refer to a data result: " + fid)
        if fig["role"] == "result":
            depiction = record.get("depiction")
            data_panel = depiction == "mixed" and any(p.get("depiction") == "data_result" for p in record.get("panels", []))
            if record.get("historical") or (depiction and depiction != "data_result" and not data_panel):
                raise ValueError("Only current data results count towards the result figures: " + fid)
            if "files" in record or "data_ids" in record:
                ids = record.get("data_ids")
                if not isinstance(ids, list) or not ids or not set(ids) <= datasets.keys():
                    raise ValueError("Missing declared result data for figure: " + fid)
    if not set(candidate_plot_ids) <= {fid for fid, f in listed.items() if f.get("axes") and f["role"] == "result"}:
        raise ValueError("Check the plotted range of every registered candidate scatter plot")


def check(root, plan, analysis, *, selection_sources=None):
    root = Path(root).resolve()
    results = {}
    issues = []
    spec = check_plan(plan)
    review = plan["review"]
    completion = analysis.get("completion_review", {})
    version = plan["model_version"]
    if version != analysis.get("model_version") or plan["plan_id"] != analysis.get("plan_id"):
        raise ValueError("Plan and analysis identify different models")
    def run_check(key, fn):
        try:
            result = fn()
        except (ValueError, KeyError, AttributeError, IndexError, TypeError, OSError, csv.Error, OverflowError) as exc:
            result = {"status": "failed", "issues": [str(exc)]}
        results[key] = result
        if result["status"] != "passed":
            issues.extend(key + ": " + str(item) for item in (result.get("issues") or [result["status"]]))

    def sources():
        declared = completion.get("claim_sources", [])
        return claim_sources.check(root, {
            "claims": declared, "results": analysis.get("results", []), "datasets": review.get("datasets", []),
            "analysis_datasets": analysis.get("datasets", []), "report": analysis["report"],
            "html_report": completion["reader_report"]["html"],
            "response_text": (completion.get("delivery") or {}).get("response_text"),
            "selection_uses": _selection_uses(root, plan, analysis, selection_sources),
            "biological_validation_passed": (review.get("independent_evidence", "biological") == "biological"
                and completion.get("axes", {}).get("independent_evaluation", {}).get("status") == "supported"),
        })

    def contrasts():
        obj = completion.get("intervention_contrasts") or {}
        claims = obj.get("claims", [])
        observed = [item["id"] for item in claims]
        planned = {r["id"]: r for r in spec["interventions"]}
        if len(set(observed)) != len(observed) or set(observed) != set(planned):
            raise ValueError("The paired contrasts must cover exactly the registered intervention result IDs")
        if not planned:
            return {"status": "passed", "applicable": False, "issues": []}
        if not set(planned).issubset({r["id"] for r in analysis["results"]}):
            raise ValueError("Intervention claim is absent from the published analysis results")
        for claim in claims:
            definition = planned[claim["id"]]
            if (any(claim.get(k) != definition[k] for k in ("column", "unit", "direction", "endpoint_definition"))
                    or not same_structure(claim.get("minimum_effect", 0), definition.get("minimum_effect", 0))):
                raise ValueError("Intervention hypothesis differs from its registered endpoint or direction")
        if obj.get("model_version", version) != version:
            raise ValueError("Mismatched intervention contrast version")
        checked = intervention_contrasts.check(root, {**obj, "model_version": version}, delivery=True)
        if checked["status"] == "passed":
            check_published_contrasts(root, completion["reader_report"], claims, checked["claims"])
        return checked

    def reader():
        obj = completion["reader_report"]
        if obj["model_version"] != version or obj["markdown"] != analysis["report"]:
            raise ValueError("Rebuild the report and version named by the adopted analysis")
        _reader_figures(root, analysis, obj, completion.get("delivery") or {}, spec.get("candidate_plot_ids", []))
        return reader_report.check(root, obj)

    run_check("claim_sources", sources)
    run_check("intervention_contrasts", contrasts)
    run_check("reader_report", reader)
    return {"status": "failed" if issues else "passed", "checks": results, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--plan", default="docs/task_plan.json")
    args = parser.parse_args()
    root = args.project.resolve()
    try:
        from current_project import resolve_current_plan
        plan = read(resolve_current_plan(root, args.plan))
        result = check(root, plan, read(local(root, plan["files"]["analysis"])))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        result = {"status": "failed", "issues": [str(exc)]}
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
