"""
normalizers.py

Pure functions: raw string in, clean value out (or None if it can't be fixed).
None always means "couldn't normalize" — we never invent a value.
"""

import re
import phonenumbers
from dateutil import parser as dateparser

# ── phones ─────────────────────────────────────────────────────────────────

def normalize_phone(raw, default_region="IN"):
    """Return E.164 string like +919876543210, or None."""
    if not raw:
        return None

    # already has a country code — parse directly
    if raw.strip().startswith("+"):
        try:
            p = phonenumbers.parse(raw, None)
            if phonenumbers.is_valid_number(p):
                return phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.E164)
        except phonenumbers.NumberParseException:
            pass
        return None

    # ambiguous national number — use formatting cues as a hint
    # "(415) 555-0192" style strongly suggests NANP / US
    regions = [default_region] + [r for r in ("IN", "US", "GB") if r != default_region]
    if re.search(r"\(\d{3}\)|\d{3}-\d{3}-\d{4}", raw):
        regions = ["US"] + [r for r in regions if r != "US"]

    for region in regions:
        try:
            p = phonenumbers.parse(raw, region)
            if phonenumbers.is_valid_number(p):
                return phonenumbers.format_number(p, phonenumbers.PhoneNumberFormat.E164)
        except phonenumbers.NumberParseException:
            continue
    return None


# ── emails ─────────────────────────────────────────────────────────────────

def normalize_email(raw):
    if not raw:
        return None
    e = raw.strip().lower()
    # quick sanity check — real validation would use a library
    if "@" not in e or "." not in e.split("@")[-1]:
        return None
    return e


# ── dates ──────────────────────────────────────────────────────────────────

def normalize_date(raw):
    """
    Turn a free-text date into 'YYYY-MM'.
    'present' / 'current' → the literal string 'present' (not a date).
    Unparseable → None.
    """
    if not raw:
        return None
    low = raw.strip().lower()
    if low in ("present", "current", "ongoing", "now"):
        return "present"
    try:
        dt = dateparser.parse(raw, default=dateparser.parse("2000-01-01"))
        return dt.strftime("%Y-%m")
    except (ValueError, OverflowError, TypeError):
        return None


# ── names ──────────────────────────────────────────────────────────────────

def normalize_name(raw):
    if not raw:
        return None
    # collapse extra spaces, strip trailing commas/periods
    cleaned = re.sub(r"\s+", " ", raw).strip(" ,.")
    if not cleaned:
        return None
    # keep mixed-case if the original has it; title-case only if all-upper or all-lower
    words = cleaned.split()
    out = []
    for w in words:
        out.append(w.capitalize() if (w.isupper() or w.islower()) else w)
    return " ".join(out)


# ── skills ─────────────────────────────────────────────────────────────────

# a small but real alias map — stands in for a full taxonomy in prod
SKILL_MAP = {
    # Python family
    "py": "Python", "python": "Python", "python3": "Python",
    # JS family
    "js": "JavaScript", "javascript": "JavaScript",
    "node": "Node.js", "nodejs": "Node.js", "node.js": "Node.js",
    "react": "React", "reactjs": "React", "react.js": "React",
    # ML / DL
    "ml": "Machine Learning", "machine learning": "Machine Learning",
    "dl": "Deep Learning", "deep learning": "Deep Learning",
    "nlp": "Natural Language Processing",
    "natural language processing": "Natural Language Processing",
    # frameworks
    "tf": "TensorFlow", "tensorflow": "TensorFlow",
    "pytorch": "PyTorch", "torch": "PyTorch",
    "sklearn": "scikit-learn", "scikit-learn": "scikit-learn",
    # data
    "pandas": "Pandas", "numpy": "NumPy", "sql": "SQL",
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL",
    # cloud / infra
    "aws": "AWS", "amazon web services": "AWS",
    "gcp": "Google Cloud Platform", "google cloud": "Google Cloud Platform",
    "azure": "Azure",
    "docker": "Docker",
    "k8s": "Kubernetes", "kubernetes": "Kubernetes",
    # tools
    "git": "Git", "github": "GitHub",
    # languages
    "java": "Java", "c++": "C++", "cpp": "C++",
    "c#": "C#", "csharp": "C#",
    "go": "Go", "golang": "Go",
    "rust": "Rust",
    # web
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django",
}

def normalize_skill(raw):
    if not raw:
        return None
    key = re.sub(r"\s+", " ", raw.strip().lower()).rstrip(".")
    canon = SKILL_MAP.get(key)
    if canon:
        return canon
    # unknown skill — title-case it so the output at least looks consistent
    clean = raw.strip()
    return clean.title() if len(clean) <= 40 else None


# ── URLs ───────────────────────────────────────────────────────────────────

def normalize_url(raw):
    if not raw:
        return None
    url = raw.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url
