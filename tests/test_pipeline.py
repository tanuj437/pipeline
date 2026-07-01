"""
tests/test_pipeline.py

Run with:  pytest tests/
"""
import os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest
from normalizers import normalize_phone, normalize_email, normalize_date, normalize_skill, normalize_name
from extract import csv_extract, resume_extract
from merge import merge
from output import project, validate
from pipeline import run

DATA = os.path.join(os.path.dirname(__file__), "..", "sample_data")
CSV  = os.path.join(DATA, "candidates.csv")
PDF  = os.path.join(DATA, "ananya_sharma.pdf")
DOCX = os.path.join(DATA, "rohit_verma.docx")
BAD  = os.path.join(DATA, "corrupted_resume.pdf")


# ── normalizers ─────────────────────────────────────────────────────────────

class TestPhone:
    def test_e164_with_country_code(self):
        assert normalize_phone("+91 98765 43210") == "+919876543210"

    def test_indian_10_digit(self):
        assert normalize_phone("9876543210") == "+919876543210"

    def test_us_parens_format(self):
        assert normalize_phone("(415) 555-0192") == "+14155550192"

    def test_garbage_returns_none(self):
        assert normalize_phone("not-a-phone") is None

    def test_empty_returns_none(self):
        assert normalize_phone("") is None
        assert normalize_phone(None) is None


class TestEmail:
    def test_lowercased(self):
        assert normalize_email("User@EXAMPLE.COM") == "user@example.com"

    def test_invalid_returns_none(self):
        assert normalize_email("notanemail") is None


class TestDate:
    def test_month_year(self):
        assert normalize_date("Jan 2022") == "2022-01"

    def test_present_passthrough(self):
        assert normalize_date("Present") == "present"
        assert normalize_date("current") == "present"

    def test_garbage_returns_none(self):
        assert normalize_date("whenever") is None


class TestSkill:
    def test_known_aliases(self):
        assert normalize_skill("py")    == "Python"
        assert normalize_skill("pytorch") == "PyTorch"
        assert normalize_skill("k8s")   == "Kubernetes"

    def test_unknown_skill_title_cased(self):
        assert normalize_skill("blockchain") == "Blockchain"

    def test_empty_returns_none(self):
        assert normalize_skill("") is None
        assert normalize_skill(None) is None


# ── extraction ───────────────────────────────────────────────────────────────

class TestCSVExtract:
    def test_basic_columns_extracted(self):
        recs = csv_extract(CSV)
        names = [f["value"] for r in recs for f in r["fields"] if f["path"] == "full_name"]
        assert "Ananya Sharma" in names
        assert "Rohit Verma" in names

    def test_missing_file_returns_empty(self):
        assert csv_extract("/does/not/exist.csv") == []

    def test_row_missing_name_and_email_warns(self):
        recs = csv_extract(CSV)
        warnings = [w for r in recs for w in r["warnings"]]
        assert any("no name or email" in w for w in warnings)


class TestResumeExtract:
    def test_pdf_extracts_email_and_skills(self):
        rec = resume_extract(PDF)
        assert not rec["is_bad"]
        emails = [f["value"] for f in rec["fields"] if f["path"] == "emails"]
        skills = [f["value"] for f in rec["fields"] if f["path"] == "skills"]
        assert "ananya.sharma@gmail.com" in emails
        assert any("python" in s.lower() for s in skills)

    def test_docx_extracts_name(self):
        rec = resume_extract(DOCX)
        names = [f["value"] for f in rec["fields"] if f["path"] == "full_name"]
        assert any("Rohit" in n for n in names)

    def test_corrupted_pdf_is_flagged_not_crashed(self):
        rec = resume_extract(BAD)
        assert rec["is_bad"]
        assert rec["warnings"]

    def test_missing_file_returns_none(self):
        assert resume_extract("/no/such/file.pdf") is None


# ── merge ────────────────────────────────────────────────────────────────────

def _rec(source, stype, name, email, phone=None, skills=None, conf=0.9):
    fields = [{"path": "full_name", "value": name,  "method": "direct", "confidence": conf}]
    if email:
        fields.append({"path": "emails", "value": email, "method": "direct", "confidence": 0.95})
    if phone:
        fields.append({"path": "phones", "value": phone, "method": "direct", "confidence": 0.9})
    for s in (skills or []):
        fields.append({"path": "skills", "value": s, "method": "section", "confidence": 0.5})
    return {"source": source, "type": stype, "is_bad": False,
            "warnings": [], "hints": {"name": name, "email": email, "phone": phone},
            "fields": fields}

class TestMerge:
    def test_same_email_merges_to_one_candidate(self):
        a = _rec("csv", "structured",   "Ananya Sharma", "a@x.com")
        b = _rec("pdf", "unstructured", "Ananya Sharma", "a@x.com", skills=["Python"])
        profiles = merge([a, b])
        assert len(profiles) == 1
        assert profiles[0]["full_name"] == "Ananya Sharma"
        assert "a@x.com" in profiles[0]["emails"]
        assert any(s["name"] == "Python" for s in profiles[0]["skills"])

    def test_different_emails_stay_separate(self):
        a = _rec("csv", "structured", "Ananya Sharma", "a@x.com")
        b = _rec("csv", "structured", "Ananya Verma",  "b@y.com")
        profiles = merge([a, b])
        assert len(profiles) == 2

    def test_fuzzy_name_match_merges_without_email(self):
        a = _rec("csv", "structured",   "Rohit Kumar Verma", None, phone="+14155550192")
        b = _rec("pdf", "unstructured", "Rohit Verma",       None)
        profiles = merge([a, b])
        assert len(profiles) == 1

    def test_structured_beats_unstructured_on_conflict(self):
        # CSV says "Ananya Sharma" (high conf), resume says "ananya sharma" (low conf)
        a = _rec("csv", "structured",   "Ananya Sharma", "a@x.com", conf=0.95)
        b = _rec("pdf", "unstructured", "ananya sharma", "a@x.com", conf=0.55)
        profiles = merge([a, b])
        assert profiles[0]["full_name"] == "Ananya Sharma"

    def test_garbage_records_excluded(self):
        good = _rec("csv", "structured", "Tanuj Saxena", "t@x.com")
        bad  = {"source": "pdf", "type": "unstructured", "is_bad": True,
                "warnings": ["corrupt"], "hints": {}, "fields": []}
        profiles = merge([good, bad])
        assert len(profiles) == 1

    def test_agreement_boosts_confidence(self):
        solo   = merge([_rec("csv", "structured", "Solo", "s@x.com")])[0]
        agreed = merge([
            _rec("csv", "structured",   "Agree", "a@x.com"),
            _rec("pdf", "unstructured", "Agree", "a@x.com"),
        ])[0]
        assert agreed["overall_confidence"] >= solo["overall_confidence"]


# ── output / projection ──────────────────────────────────────────────────────

class TestProjection:
    def _profile(self):
        return {
            "candidate_id": "123", "full_name": "Test User",
            "emails": ["test@x.com", "test2@x.com"], "phones": ["+919876543210"],
            "links": {"linkedin": "https://linkedin.com/in/test", "github": None,
                      "portfolio": None, "other": []},
            "headline": "Data Scientist", "years_experience": None,
            "skills": [{"name": "Python", "confidence": 0.9, "sources": ["csv"]}],
            "experience": [], "education": [], "provenance": [],
            "overall_confidence": 0.85,
        }

    def test_default_projection_returns_all_canonical_fields(self):
        p = project(self._profile())
        assert "full_name" in p
        assert "skills" in p

    def test_custom_config_renames_field(self):
        config = {
            "fields": [
                {"path": "name",  "from": "full_name",  "type": "string"},
                {"path": "email", "from": "emails[0]",  "type": "string"},
            ],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "null",
        }
        p = project(self._profile(), config)
        assert "name"  in p and p["name"]  == "Test User"
        assert "email" in p and p["email"] == "test@x.com"
        assert "full_name" not in p

    def test_skills_flatten_map(self):
        config = {
            "fields": [{"path": "skills", "from": "skills[].name", "type": "string[]"}],
            "include_confidence": False, "include_provenance": False, "on_missing": "null",
        }
        p = project(self._profile(), config)
        assert p["skills"] == ["Python"]

    def test_on_missing_omit_drops_key(self):
        config = {
            "fields": [{"path": "years_experience", "type": "number"}],
            "include_confidence": False, "include_provenance": False, "on_missing": "omit",
        }
        p = project(self._profile(), config)
        assert "years_experience" not in p

    def test_on_missing_error_raises(self):
        from output import MissingRequiredField
        config = {
            "fields": [{"path": "years_experience", "type": "number", "required": True}],
            "include_confidence": False, "include_provenance": False, "on_missing": "error",
        }
        with pytest.raises(MissingRequiredField):
            project(self._profile(), config)


# ── end-to-end ───────────────────────────────────────────────────────────────

class TestEndToEnd:
    def test_full_run_on_sample_inputs(self):
        result = run(csv_files=[CSV], resume_files=[PDF, DOCX])
        assert result["candidate_count"] >= 3
        names = {r["profile"]["full_name"] for r in result["results"] if r["profile"]}
        assert "Ananya Sharma" in names
        assert "Rohit Verma"   in names

    def test_all_profiles_are_valid(self):
        result = run(csv_files=[CSV], resume_files=[PDF, DOCX])
        for r in result["results"]:
            assert r["ok"] is True
            assert r["validation_errors"] == []

    def test_output_is_json_serializable(self):
        result = run(csv_files=[CSV], resume_files=[PDF])
        json.dumps(result)   # raises if not serializable

    def test_corrupt_resume_never_crashes_run(self):
        result = run(csv_files=[CSV], resume_files=[BAD])
        assert any("corrupted_resume" in w for w in result["warnings"])
        assert result["candidate_count"] > 0

    def test_phones_normalized_to_e164(self):
        result = run(csv_files=[CSV], resume_files=[DOCX])
        rohit = next(r["profile"] for r in result["results"]
                     if r["profile"] and r["profile"]["full_name"] == "Rohit Verma")
        assert all(p.startswith("+") for p in rohit["phones"])

    def test_skills_are_canonicalized(self):
        result = run(resume_files=[DOCX])
        rohit = result["results"][0]["profile"]
        skill_names = {s["name"] for s in rohit["skills"]}
        assert "PyTorch" in skill_names
        assert "Kubernetes" in skill_names

    def test_custom_config_applied(self):
        config = {
            "fields": [
                {"path": "full_name",    "type": "string", "required": True},
                {"path": "primary_email","from": "emails[0]", "type": "string"},
                {"path": "skill_list",   "from": "skills[].name", "type": "string[]"},
            ],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "omit",
        }
        result = run(csv_files=[CSV], config=config)
        for r in result["results"]:
            if r["profile"]:
                keys = set(r["profile"].keys())
                assert keys <= {"full_name", "primary_email", "skill_list"}

    def test_ananya_csv_duplicates_deduped_to_one_candidate(self):
        # two CSV rows with same email → should collapse into one profile
        result = run(csv_files=[CSV])
        names = [r["profile"]["full_name"] for r in result["results"] if r["profile"]]
        assert names.count("Ananya Sharma") == 1

    def test_identity_less_row_becomes_lone_singleton(self):
        result = run(csv_files=[CSV])
        orphans = [r for r in result["results"]
                   if r["profile"] and r["profile"]["full_name"] is None]
        assert len(orphans) == 1
        assert orphans[0]["profile"]["headline"] == "Unknown Startup"
