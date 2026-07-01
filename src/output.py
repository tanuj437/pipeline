"""
output.py

Takes a canonical profile dict and reshapes it into whatever the config
asks for.  The merge engine never sees configs — it always produces one
full canonical record.  This layer is the only thing that knows about
output shapes.

Config format:
{
  "fields": [
    { "path": "full_name",    "type": "string",   "required": true },
    { "path": "primary_email","from": "emails[0]","type": "string" },
    { "path": "phone",        "from": "phones[0]","type": "string", "normalize": "E164" },
    { "path": "skills",       "from": "skills[].name", "type": "string[]" }
  ],
  "include_confidence": true,
  "include_provenance": true,
  "on_missing": "null"    ← or "omit" or "error"
}

If "fields" is omitted, the full default schema is emitted as-is.
"""

import re
from normalizers import normalize_phone, normalize_skill

# ── defaults: what you get if you pass no config ───────────────────────────

DEFAULT_FIELDS = [
    {"path": "candidate_id",     "type": "string"},
    {"path": "full_name",        "type": "string"},
    {"path": "emails",           "type": "string[]"},
    {"path": "phones",           "type": "string[]"},
    {"path": "location",         "type": "object"},
    {"path": "links",            "type": "object"},
    {"path": "headline",         "type": "string"},
    {"path": "years_experience", "type": "number"},
    {"path": "skills",           "type": "object[]"},
    {"path": "experience",       "type": "object[]"},
    {"path": "education",        "type": "object[]"},
]

# normalizer functions keyed by the config's "normalize" value
NORMALIZERS = {
    "E164":      normalize_phone,
    "canonical": normalize_skill,
}

_ARRAY_IDX = re.compile(r"^(\w+)\[(\d*)\]$")


# ── public entry point ─────────────────────────────────────────────────────

class MissingRequiredField(Exception):
    pass


def project(profile, config=None):
    """
    Returns a plain dict shaped by config.
    Raises MissingRequiredField if on_missing='error' and a required field is absent.
    """
    config       = config or {}
    field_specs  = config.get("fields") or DEFAULT_FIELDS
    inc_conf     = config.get("include_confidence", True)
    inc_prov     = config.get("include_provenance", True)
    on_missing   = config.get("on_missing", "null")

    out = {}

    for spec in field_specs:
        out_key    = spec["path"]
        from_path  = spec.get("from", out_key)
        norm_key   = spec.get("normalize")
        required   = spec.get("required", False)

        value = _resolve(profile, from_path)
        value = _apply_norm(value, norm_key)

        is_empty = value is None or value == [] or value == {}

        if is_empty:
            if required and on_missing == "error":
                raise MissingRequiredField(
                    f"required field '{out_key}' is missing for {profile.get('candidate_id')}"
                )
            if on_missing == "omit":
                continue
            out[out_key] = None
        else:
            out[out_key] = value

    if inc_conf:
        out["overall_confidence"] = profile.get("overall_confidence", 0.0)
    if inc_prov:
        out["provenance"] = profile.get("provenance", [])

    return out


def validate(output, field_specs):
    """
    Returns a list of human-readable error strings (empty list = all good).
    """
    errors = []
    type_checks = {
        "string":   lambda v: isinstance(v, str),
        "number":   lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean":  lambda v: isinstance(v, bool),
        "string[]": lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v),
        "object":   lambda v: isinstance(v, dict),
        "object[]": lambda v: isinstance(v, list) and all(isinstance(i, dict) for i in v),
    }
    for spec in field_specs:
        key = spec["path"]
        if key not in output:
            if spec.get("required"):
                errors.append(f"required field '{key}' missing from output")
            continue
        val = output[key]
        if val is None:
            continue   # null is allowed — on_missing handles emptiness policy
        declared = spec.get("type", "string")
        check = type_checks.get(declared, lambda _: True)
        if not check(val):
            errors.append(f"'{key}': expected {declared}, got {type(val).__name__}")
    return errors


# ── resolver ───────────────────────────────────────────────────────────────

def _resolve(obj, path):
    """
    Resolve a path like 'emails[0]', 'links.linkedin', 'skills[].name'
    against a nested dict / list.
    """
    # flatten-map: 'skills[].name' → list of every element's 'name' key
    if "[]." in path:
        list_part, tail = path.split("[].", 1)
        seq = obj.get(list_part) if isinstance(obj, dict) else None
        if not isinstance(seq, list):
            return None
        return [_resolve(item, tail) for item in seq if item is not None]

    parts = path.split(".")
    current = obj
    for part in parts:
        if current is None:
            return None
        m = _ARRAY_IDX.match(part)
        if m:
            key, idx = m.group(1), m.group(2)
            seq = current.get(key) if isinstance(current, dict) else None
            if not isinstance(seq, list):
                return None
            if idx == "":
                current = seq
            else:
                i = int(idx)
                current = seq[i] if 0 <= i < len(seq) else None
        else:
            current = current.get(part) if isinstance(current, dict) else None
    return current


def _apply_norm(value, norm_key):
    if not norm_key or value is None:
        return value
    fn = NORMALIZERS.get(norm_key)
    if not fn:
        return value
    if isinstance(value, list):
        return [v for v in (fn(item) for item in value) if v is not None]
    return fn(value)
