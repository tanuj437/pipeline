"""
extract.py

Two extractors:
  - csv_extract(path)    → list of raw candidate dicts  (structured source)
  - resume_extract(path) → single raw candidate dict     (unstructured source)

Extractors only read data.  They don't normalize or merge anything.
Each field comes back with a confidence score (how sure are we that we
read the right thing?) and a method tag (how did we get it?).

A "raw candidate" is just a plain dict:
{
  "source":    "recruiter_csv" | "resume:filename.pdf",
  "type":      "structured" | "unstructured",
  "is_bad":    bool,           # True = whole source was unreadable
  "warnings":  [str],
  "hints":     { name, email, phone },   # used for matching candidates
  "fields": [
      { "path": "full_name", "value": "Tanuj Saxena",
        "method": "direct_column", "confidence": 0.95 },
      ...
  ]
}
"""

import csv
import os
import re
from typing import List, Dict, Any

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(\+?\d[\d\-\.\s()]{7,}\d)")
LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w\-/]+", re.I)
GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[\w\-/]+", re.I)
DATE_RANGE_RE = re.compile(
    r"(?P<start>[A-Za-z]{3,9}\.?\s*\d{4}|\d{4})"
    r"\s*[-–—to]+\s*"
    r"(?P<end>present|current|[A-Za-z]{3,9}\.?\s*\d{4}|\d{4})",
    re.I,
)

# section headings we look for in resumes
SECTION_KEYS = {
    "skills":     ["skills", "technical skills", "core competencies", "technologies"],
    "experience": ["experience", "work experience", "professional experience",
                   "employment history", "work history"],
    "education":  ["education", "academic background", "qualifications"],
}


# ── CSV ────────────────────────────────────────────────────────────────────

def csv_extract(path: str) -> List[Dict]:
    results = []
    if not path or not os.path.exists(path):
        return results

    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return results

            # normalize column headers (strip whitespace, lowercase)
            headers = {h: h.strip().lower() for h in reader.fieldnames}

            for i, row in enumerate(reader, start=2):   # row 1 = header
                norm = {
                    headers.get(k, k): (v.strip() if isinstance(v, str) else v)
                    for k, v in row.items() if k is not None
                }

                name    = norm.get("name")      or None
                email   = norm.get("email")     or None
                phone   = norm.get("phone")     or None
                company = norm.get("current_company") or None
                title   = norm.get("title")     or None

                # skip completely empty rows
                if not any([name, email, phone, company, title]):
                    continue

                rec = _blank_record("recruiter_csv", "structured")
                rec["hints"] = {"name": name, "email": email, "phone": phone}

                if not name and not email:
                    rec["warnings"].append(
                        f"row {i}: no name or email — will create a low-confidence singleton"
                    )

                if name:
                    rec["fields"].append(_field("full_name", name, "direct_column", 0.95))
                if email:
                    rec["fields"].append(_field("emails", email, "direct_column", 0.95))
                if phone:
                    rec["fields"].append(_field("phones", phone, "direct_column", 0.90))
                if company or title:
                    rec["fields"].append(_field("current_job",
                                                {"company": company, "title": title},
                                                "direct_column", 0.85))
                if title:
                    rec["fields"].append(_field("headline", title, "direct_column", 0.60))

                results.append(rec)

    except (OSError, UnicodeDecodeError, csv.Error) as e:
        bad = _blank_record("recruiter_csv", "structured")
        bad["is_bad"] = True
        bad["warnings"].append(f"could not read CSV: {e}")
        results.append(bad)

    return results


# ── Resume (PDF / DOCX / TXT) ──────────────────────────────────────────────

def resume_extract(path: str) -> Dict:
    if not path or not os.path.exists(path):
        return None

    filename = os.path.basename(path)
    rec = _blank_record(f"resume:{filename}", "unstructured")

    # step 1: get text out of the file
    try:
        text = _read_file(path)
    except Exception as e:
        rec["is_bad"] = True
        rec["warnings"].append(f"could not read {filename}: {e}")
        return rec

    if not text or not text.strip():
        rec["is_bad"] = True
        rec["warnings"].append(f"no extractable text in {filename}")
        return rec

    lines = text.splitlines()

    # step 2: split into sections
    sections = _split_sections(lines)
    header_lines = sections.get("_header", [])

    # step 3: pull out fields
    name = _guess_name(header_lines)
    if name:
        rec["fields"].append(_field("full_name", name, "heuristic_name", 0.55))

    for email in _unique(EMAIL_RE.findall(text)):
        rec["fields"].append(_field("emails", email, "regex", 0.90))

    for phone_raw in _unique(PHONE_RE.findall(text)):
        digits = re.sub(r"\D", "", phone_raw)
        if 7 <= len(digits) <= 15:
            rec["fields"].append(_field("phones", phone_raw, "regex", 0.60))

    li = LINKEDIN_RE.search(text)
    if li:
        rec["fields"].append(_field("links.linkedin", li.group(0), "regex", 0.85))

    gh = GITHUB_RE.search(text)
    if gh:
        rec["fields"].append(_field("links.github", gh.group(0), "regex", 0.85))

    for skill_text in _parse_skills(sections.get("skills", [])):
        rec["fields"].append(_field("skills", skill_text, "section", 0.50))

    for edu in _parse_education(sections.get("education", [])):
        rec["fields"].append(_field("education", edu, "section", 0.55))

    for exp in _parse_experience(sections.get("experience", [])):
        rec["fields"].append(_field("experience", exp, "section", 0.50))

    # headline: use the first non-contact-info line after the name
    headline = _guess_headline(header_lines, name)
    if headline:
        rec["fields"].append(_field("headline", headline, "heuristic_header", 0.45))

    rec["hints"] = {
        "name":  name,
        "email": (EMAIL_RE.findall(text) or [None])[0],
        "phone": (PHONE_RE.findall(text) or [None])[0],
    }

    if not rec["fields"]:
        rec["warnings"].append(f"no recognizable fields found in {filename}")

    return rec


# ── helpers ────────────────────────────────────────────────────────────────

def _blank_record(source, source_type):
    return {
        "source":   source,
        "type":     source_type,
        "is_bad":   False,
        "warnings": [],
        "hints":    {},
        "fields":   [],
    }

def _field(path, value, method, confidence):
    return {"path": path, "value": value, "method": method, "confidence": confidence}

def _unique(lst):
    seen = set()
    out = []
    for item in lst:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _read_file(path):
    ext = os.path.splitext(path)[1].lower()

    if ext == ".pdf":
        import pdfplumber
        pages = []
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    pages.append(t)
        return "\n".join(pages)

    if ext == ".docx":
        import docx
        doc = docx.Document(path)
        return "\n".join(p.text for p in doc.paragraphs)

    # .txt or anything else
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def _split_sections(lines):
    """
    Walk through resume lines.  When a short line exactly matches a known
    section heading (case-insensitive), start a new section.  Everything
    else goes into the current section.
    """
    sections = {"_header": []}
    current = "_header"

    for line in lines:
        stripped = line.strip()
        lower = stripped.lower().rstrip(":")

        # a section heading is short, doesn't contain digits, matches our list
        matched = None
        if 0 < len(lower) <= 45 and not re.search(r"\d{4}", lower):
            for key, aliases in SECTION_KEYS.items():
                if lower in aliases:
                    matched = key
                    break

        if matched:
            current = matched
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(line)

    return sections


def _guess_name(header_lines):
    """The name is usually the first short, alpha-only, title-cased line."""
    for line in header_lines[:6]:
        s = line.strip()
        if not s:
            continue
        if EMAIL_RE.search(s) or PHONE_RE.search(s):
            continue
        words = s.split()
        if 1 <= len(words) <= 5 and all(re.match(r"[A-Za-z\-\.]+$", w) for w in words):
            return s
    return None


def _guess_headline(header_lines, name):
    """Line right after the name that isn't contact info."""
    found_name = False
    for line in header_lines[:10]:
        s = line.strip()
        if not s:
            continue
        if name and s == name:
            found_name = True
            continue
        if found_name:
            if EMAIL_RE.search(s) or PHONE_RE.search(s) or LINKEDIN_RE.search(s):
                continue
            if len(s) > 5:
                return s
    return None


def _parse_skills(lines):
    """Flatten skill lines into individual skill names."""
    text = " ".join(lines)
    if not text.strip():
        return []
    parts = re.split(r"[,•|;\n·]", text)
    skills = []
    for p in parts:
        s = p.strip(" -\t•")
        if s and 1 <= len(s) <= 40:
            skills.append(s)
    return skills


def _parse_blocks(lines):
    """Split lines into paragraph blocks separated by blank lines."""
    blocks = []
    current = []
    for line in lines:
        if line.strip() == "" and current:
            blocks.append(current)
            current = []
        elif line.strip():
            current.append(line.strip())
    if current:
        blocks.append(current)
    return blocks


def _parse_education(lines):
    entries = []
    for block in _parse_blocks(lines):
        joined = " | ".join(block)
        year = re.search(r"(19|20)\d{2}", joined)
        entries.append({
            "institution": block[0] if block else None,
            "degree":      block[1] if len(block) > 1 else None,
            "field":       None,
            "end_year":    int(year.group(0)) if year else None,
        })
    return entries


def _parse_experience(lines):
    entries = []
    for block in _parse_blocks(lines):
        joined = " | ".join(block)
        dm = DATE_RANGE_RE.search(joined)
        entries.append({
            "company": block[0] if block else None,
            "title":   block[1] if len(block) > 1 else None,
            "start":   dm.group("start") if dm else None,
            "end":     dm.group("end")   if dm else None,
            "summary": " ".join(block[2:]) if len(block) > 2 else None,
        })
    return entries
