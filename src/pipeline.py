"""
pipeline.py

The orchestrator.  Everything in order:
  detect → extract → merge → project → validate

This is what main.py calls.  It never raises on bad input — errors
and warnings are collected and returned alongside the results.
"""

from extract import csv_extract, resume_extract
from merge import merge
from output import project, validate, DEFAULT_FIELDS, MissingRequiredField


def run(csv_files=None, resume_files=None, config=None):
    csv_files    = csv_files    or []
    resume_files = resume_files or []
    config       = config       or {}

    # ── 1. extract ────────────────────────────────────────────────────────
    all_records = []
    warnings    = []

    for path in csv_files:
        recs = csv_extract(path)
        all_records += recs
        for r in recs:
            warnings += [f"[{r['source']}] {w}" for w in r["warnings"]]

    for path in resume_files:
        rec = resume_extract(path)
        if rec is None:
            warnings.append(f"[resume] file not found: {path}")
            continue
        all_records.append(rec)
        warnings += [f"[{rec['source']}] {w}" for w in rec["warnings"]]

    # ── 2. merge (match + normalize + resolve conflicts + confidence) ─────
    profiles = merge(all_records)

    # ── 3. project + validate each candidate ─────────────────────────────
    field_specs = config.get("fields") or DEFAULT_FIELDS
    results = []

    for profile in profiles:
        try:
            projected = project(profile, config)
            errors    = validate(projected, field_specs)
            results.append({
                "ok":               len(errors) == 0,
                "profile":          projected,
                "validation_errors": errors,
            })
        except MissingRequiredField as e:
            results.append({
                "ok":               False,
                "profile":          None,
                "validation_errors": [str(e)],
            })

    return {
        "candidate_count": len(profiles),
        "results":         results,
        "warnings":        warnings,
    }
