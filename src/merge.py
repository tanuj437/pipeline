"""
merge.py

Takes raw records from all sources and produces one canonical profile dict
per unique candidate.

Matching: email (exact) > phone E.164 (exact) > fuzzy name (token-set ≥ 90)
Uses union-find so chained matches (A↔B by email, B↔C by phone) all end up
in the same cluster — important when someone appears in both the CSV and a
resume with only a name in common.

Conflict resolution: highest weighted confidence wins.
  weighted_confidence = extractor_confidence × source_type_weight
  structured (CSV) gets weight 1.0, unstructured (resume) gets 0.85.
  If two values tie, prefer structured, then pick deterministically by source name.

Confidence boost from agreement: when multiple sources agree on the same
normalized value, combined confidence = 1 − Π(1 − c_i)
(probabilistic OR: two weak guesses that agree are together more reliable
than either alone, but not magically 100%).
"""

import uuid
from rapidfuzz import fuzz
from normalizers import (
    normalize_phone, normalize_email, normalize_name,
    normalize_skill, normalize_date, normalize_url,
)


# structured sources (CSV) get a reliability bump over unstructured (resume)
SOURCE_WEIGHT = {"structured": 1.0, "unstructured": 0.85}


# ── public entry point ─────────────────────────────────────────────────────

def merge(records):
    """
    records: list of raw record dicts (from extract.py)
    returns: list of canonical profile dicts
    """
    usable = [r for r in records if r and not r["is_bad"]]
    clusters = _cluster(usable)

    profiles = []
    for cluster in clusters:
        profiles.append(_build_profile(cluster))
    return profiles


# ── clustering ─────────────────────────────────────────────────────────────

def _cluster(records):
    n = len(records)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    emails = [normalize_email(r["hints"].get("email")) for r in records]
    phones = [normalize_phone(r["hints"].get("phone")) for r in records]
    names  = [normalize_name(r["hints"].get("name"))   for r in records]

    for i in range(n):
        for j in range(i + 1, n):
            # email match — strongest signal
            if emails[i] and emails[i] == emails[j]:
                union(i, j)
                continue
            # phone match — strong signal
            if phones[i] and phones[i] == phones[j]:
                union(i, j)
                continue
            # fuzzy name match — weakest, but handles typos & middle names
            if names[i] and names[j]:
                score = fuzz.token_set_ratio(names[i].lower(), names[j].lower())
                if score >= 90:
                    union(i, j)

    groups = {}
    for idx, r in enumerate(records):
        groups.setdefault(find(idx), []).append(r)
    return list(groups.values())


# ── building one canonical profile from a cluster ──────────────────────────

def _build_profile(cluster):
    profile = {
        "candidate_id":     str(uuid.uuid4()),
        "full_name":        None,
        "emails":           [],
        "phones":           [],
        "location":         {"city": None, "region": None, "country": None},
        "links":            {"linkedin": None, "github": None, "portfolio": None, "other": []},
        "headline":         None,
        "years_experience": None,
        "skills":           [],
        "experience":       [],
        "education":        [],
        "provenance":       [],
        "overall_confidence": 0.0,
    }

    all_confidences = []

    # ── scalar fields ──────────────────────────────────────────────────────
    for canon_path, normalizer in [
        ("full_name",      normalize_name),
        ("headline",       lambda v: v.strip() if v else None),
        ("links.linkedin", normalize_url),
        ("links.github",   normalize_url),
    ]:
        result = _pick_winner(cluster, canon_path, normalizer)
        if result:
            val, prov, conf = result
            _set_nested(profile, canon_path, val)
            profile["provenance"] += prov
            all_confidences.append(conf)

    # ── list fields (union of distinct normalized values) ──────────────────
    for canon_path, normalizer in [
        ("emails", normalize_email),
        ("phones", normalize_phone),
    ]:
        for val, prov, conf in _collect_list(cluster, canon_path, normalizer):
            profile[canon_path].append(val)
            profile["provenance"] += prov
            all_confidences.append(conf)

    # ── skills ────────────────────────────────────────────────────────────
    profile["skills"] = _merge_skills(cluster)
    for s in profile["skills"]:
        all_confidences.append(s["confidence"])
        for src in s["sources"]:
            profile["provenance"].append({"field": f"skills.{s['name']}", "source": src, "method": "merged"})

    # ── experience ────────────────────────────────────────────────────────
    profile["experience"] = _merge_experience(cluster)

    # ── education ─────────────────────────────────────────────────────────
    profile["education"] = _merge_education(cluster)

    profile["overall_confidence"] = (
        round(sum(all_confidences) / len(all_confidences), 3)
        if all_confidences else 0.0
    )

    return profile


# ── field-level helpers ────────────────────────────────────────────────────

def _weighted_conf(field, source_type):
    return field["confidence"] * SOURCE_WEIGHT.get(source_type, 0.8)

def _prob_or(confs):
    """Probabilistic-OR: combine independent confidence estimates."""
    prod = 1.0
    for c in confs:
        prod *= (1.0 - max(0.0, min(1.0, c)))
    return round(1.0 - prod, 3)


def _pick_winner(cluster, path, normalizer):
    """Find every value at `path` across the cluster, normalize them, return
    the most-confident winner with combined provenance."""
    candidates = []
    for rec in cluster:
        for f in rec["fields"]:
            if f["path"] != path:
                continue
            val = normalizer(f["value"]) if normalizer else f["value"]
            if val is None:
                continue
            candidates.append({
                "value":       val,
                "source":      rec["source"],
                "source_type": rec["type"],
                "method":      f["method"],
                "wconf":       _weighted_conf(f, rec["type"]),
            })
    if not candidates:
        return None

    # sort: highest wconf first, then prefer structured, then source name for determinism
    candidates.sort(key=lambda c: (c["wconf"], c["source_type"] == "structured", c["source"]),
                    reverse=True)
    winner_val = candidates[0]["value"]
    agreeing   = [c for c in candidates if c["value"] == winner_val]
    conf       = _prob_or([c["wconf"] for c in agreeing])
    prov       = [{"field": path, "source": c["source"], "method": c["method"]}
                  for c in agreeing]
    return winner_val, prov, conf


def _collect_list(cluster, path, normalizer):
    """Union of all distinct normalized values for a list field."""
    seen = {}
    for rec in cluster:
        for f in rec["fields"]:
            if f["path"] != path:
                continue
            val = normalizer(f["value"]) if normalizer else f["value"]
            if val is None:
                continue
            seen.setdefault(val, []).append({
                "source": rec["source"],
                "method": f["method"],
                "wconf":  _weighted_conf(f, rec["type"]),
            })
    results = []
    for val, evidences in seen.items():
        conf = _prob_or([e["wconf"] for e in evidences])
        prov = [{"field": path, "source": e["source"], "method": e["method"]}
                for e in evidences]
        results.append((val, prov, conf))
    return results


def _merge_skills(cluster):
    """Canonical skill name → {confidence, sources}."""
    seen = {}
    for rec in cluster:
        for f in rec["fields"]:
            if f["path"] != "skills":
                continue
            canon = normalize_skill(f["value"])
            if not canon:
                continue
            seen.setdefault(canon, []).append({
                "source": rec["source"],
                "wconf":  _weighted_conf(f, rec["type"]),
            })
    skills = []
    for name, evidences in sorted(seen.items()):
        skills.append({
            "name":       name,
            "confidence": _prob_or([e["wconf"] for e in evidences]),
            "sources":    sorted({e["source"] for e in evidences}),
        })
    return skills


def _merge_experience(cluster):
    raw = []
    for rec in cluster:
        for f in rec["fields"]:
            if f["path"] == "experience":
                raw.append(dict(f["value"]))
            elif f["path"] == "current_job":
                raw.append({
                    "company": f["value"].get("company"),
                    "title":   f["value"].get("title"),
                    "start":   None, "end": "present", "summary": None,
                })

    merged = []
    for entry in raw:
        company = (entry.get("company") or "").strip() or None
        title   = (entry.get("title")   or "").strip() or None
        if not company and not title:
            continue
        start = normalize_date(entry.get("start"))
        end   = normalize_date(entry.get("end"))

        # find an existing entry with a similar company name (handles minor spelling diffs)
        match = None
        for existing in merged:
            sim = fuzz.token_set_ratio(
                (company or "").lower(),
                (existing["company"] or "").lower()
            )
            if sim >= 85:
                match = existing
                break

        if match is None:
            merged.append({"company": company, "title": title,
                           "start": start, "end": end, "summary": entry.get("summary")})
        else:
            # keep richest data from either source
            if entry.get("summary") and not match["summary"]:
                match["summary"] = entry["summary"]
            match["start"] = match["start"] or start
            match["end"]   = match["end"]   or end
            if company and len(company) > len(match["company"] or ""):
                match["company"] = company
            if title and len(title) > len(match["title"] or ""):
                match["title"] = title

    return merged


def _merge_education(cluster):
    raw = []
    for rec in cluster:
        for f in rec["fields"]:
            if f["path"] == "education":
                raw.append(f["value"])

    merged = {}
    for d in raw:
        inst = (d.get("institution") or "").strip() or None
        if not inst:
            continue
        key = inst.lower()
        if key not in merged:
            merged[key] = {"institution": inst, "degree": d.get("degree"),
                           "field": d.get("field"), "end_year": d.get("end_year")}
        else:
            merged[key]["degree"]   = merged[key]["degree"]   or d.get("degree")
            merged[key]["end_year"] = merged[key]["end_year"] or d.get("end_year")
    return list(merged.values())


def _set_nested(d, path, value):
    """Set d['links']['github'] from path='links.github'."""
    parts = path.split(".")
    for part in parts[:-1]:
        d = d.setdefault(part, {})
    d[parts[-1]] = value
