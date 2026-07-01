# Candidate Profile Pipeline

Normalizes and merges candidate data from multiple sources (recruiter CSV exports
and resume files) into one canonical JSON profile per person.

**Tanuj Saxena** · tanuj.saxena.rks@gmail.com

---

## What it does

- Reads **recruiter CSVs** (structured) and **resume files** (PDF / DOCX / TXT, unstructured)
- Matches the same person across sources via email → phone → fuzzy name (union-find)
- Resolves conflicts (structured sources win over unstructured; agreement boosts confidence)
- Normalizes phones → E.164, dates → YYYY-MM, skills → canonical names
- Tracks provenance: every field points back to the source and method that produced it
- Reshapes output at runtime via a config file: rename fields, subset, choose what to do
  when a value is missing (`null` / `omit` / `error`)

---

## Setup

```bash
pip install -r requirements.txt
```

That's it. No package install needed — everything runs from the project root.

---

## Run it with your own resume

```bash
python main.py --resume /path/to/your_resume.pdf
```

With a recruiter CSV too:

```bash
python main.py --resume /path/to/your_resume.pdf --csv sample_data/candidates.csv
```

Write output to a file:

```bash
python main.py --resume your_resume.pdf --out output/result.json
```

Use a custom output shape:

```bash
# compact: subset of fields, renamed keys, no provenance
python main.py --resume your_resume.pdf --config configs/compact.json

# strict: required fields, error if missing
python main.py --resume your_resume.pdf --config configs/strict.json
```

Multiple resumes and/or CSVs:

```bash
python main.py \
  --csv sample_data/candidates.csv \
  --resume sample_data/ananya_sharma.pdf \
  --resume sample_data/rohit_verma.docx \
  --out output/default_output.json
```

---

## Run the demo on sample inputs

Generate the sample resume PDFs/DOCXs first (only needed once):

```bash
python make_sample_resumes.py
```

Then run the full pipeline:

```bash
# full canonical schema
python main.py \
  --csv sample_data/candidates.csv \
  --resume sample_data/ananya_sharma.pdf \
  --resume sample_data/rohit_verma.docx \
  --resume sample_data/corrupted_resume.pdf \
  --out output/default_output.json

# compact ATS-style output
python main.py \
  --csv sample_data/candidates.csv \
  --resume sample_data/ananya_sharma.pdf \
  --resume sample_data/rohit_verma.docx \
  --config configs/compact.json \
  --out output/compact_output.json
```

---

## Run tests

```bash
PYTHONPATH=src pytest tests/ -v
```

40 tests covering normalization, candidate matching/conflict resolution,
projection config, and end-to-end behavior including edge cases.

---

## Project layout

```
main.py                  ← entry point (run this)
make_sample_resumes.py   ← generates sample PDF/DOCX fixtures
requirements.txt

src/
  extract.py             ← pull fields from CSV and resume files
  normalizers.py         ← phone/date/skill/email normalization
  merge.py               ← candidate matching, conflict resolution, confidence
  output.py              ← config-driven projection + validation
  pipeline.py            ← orchestrates all stages

configs/
  default.json           ← full schema (same as passing no config)
  compact.json           ← ATS-style: subset of fields, renamed, no provenance
  strict.json            ← required fields, on_missing=error

sample_data/
  candidates.csv         ← recruiter export with edge cases baked in
  ananya_sharma.pdf      ← generated sample PDF resume
  rohit_verma.docx       ← generated sample DOCX resume
  corrupted_resume.pdf   ← deliberately bad file (tests graceful degradation)

output/
  default_output.json    ← produced by the demo commands above
  compact_output.json

tests/
  test_pipeline.py       ← full test suite
```

---

## Output schema

```json
{
  "candidate_count": 4,
  "results": [
    {
      "ok": true,
      "profile": {
        "candidate_id": "...",
        "full_name": "Ananya Sharma",
        "emails": ["ananya.sharma@gmail.com"],
        "phones": ["+919876543210"],
        "location": { "city": null, "region": null, "country": null },
        "links": { "linkedin": "https://linkedin.com/in/ananyasharma-ds", ... },
        "headline": "Senior Data Analyst",
        "years_experience": null,
        "skills": [
          { "name": "Python", "confidence": 0.836, "sources": ["recruiter_csv", "resume:..."] }
        ],
        "experience": [ { "company": "DataNova Systems", "title": "Senior Data Analyst",
                          "start": "2022-01", "end": "present", "summary": "..." } ],
        "education": [ { "institution": "IIT Bombay", "degree": "B.Tech, Computer Science",
                         "field": null, "end_year": 2019 } ],
        "provenance": [ { "field": "full_name", "source": "recruiter_csv", "method": "direct_column" } ],
        "overall_confidence": 0.614
      },
      "validation_errors": []
    }
  ],
  "warnings": [
    "[resume:corrupted_resume.pdf] could not read corrupted_resume.pdf: ..."
  ]
}
```

---

## Design decisions worth noting

**Why extractors never normalize.**  
Extract and normalize are separate steps. This makes each extractor easy to test
in isolation and keeps the normalization logic in one place (normalizers.py) rather
than scattered across sources.

**Why structured sources win conflicts.**  
A CSV column is a labeled field that someone deliberately exported. A value pulled
from resume prose via regex could be from anywhere. Structured gets a 1.0x weight;
unstructured gets 0.85x. Agreement across both sources further boosts confidence via
probabilistic-OR (1 − Π(1 − cᵢ)).

**Why `on_missing="error"` fails per-candidate, not the whole run.**  
The orchestrator catches `MissingRequiredField` per candidate and records it in
`validation_errors`. One candidate missing a required LinkedIn URL shouldn't abort
4,999 other profiles.

**Phone region ambiguity.**  
A bare 10-digit number like `4155550192` is numerically valid under both the US and
Indian numbering plans (libphonenumber confirms this). We use a formatting heuristic —
US-style `(415) 555-0192` / `415-555-0192` punctuation strongly implies NANP — as a
tiebreaker. This is a heuristic, not a guarantee.

---

## Assumptions

- CSV must have columns: `name, email, phone, current_company, title` (case-insensitive, order-independent)
- Phone numbers without a country code are assumed Indian by default; US is tried next
- Skill canonicalization uses a small hand-built alias map (see `normalizers.py`) — a
  production system would plug in an ESCO / LinkedIn skills taxonomy here
- `years_experience` is left null for now (derivable from experience date ranges, skipped for scope)
