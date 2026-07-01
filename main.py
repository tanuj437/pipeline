"""
main.py  —  run the pipeline from the command line

Examples
--------
# just a resume (your own PDF)
python main.py --resume my_resume.pdf

# resume + recruiter CSV
python main.py --resume my_resume.pdf --csv sample_data/candidates.csv

# custom output shape (subset of fields, renamed keys)
python main.py --resume my_resume.pdf --config configs/compact.json

# write output to a file instead of stdout
python main.py --resume my_resume.pdf --out output/result.json
"""

import argparse
import json
import sys
import os

# make sure ./src is importable without installing the package
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from pipeline import run


def main():
    p = argparse.ArgumentParser(
        description="Candidate profile normalizer: CSV + resume → canonical JSON"
    )
    p.add_argument("--resume", action="append", default=[],
                   metavar="FILE",
                   help="resume file (.pdf / .docx / .txt), repeatable")
    p.add_argument("--csv", action="append", default=[],
                   metavar="FILE",
                   help="recruiter CSV export, repeatable")
    p.add_argument("--config", default=None,
                   metavar="FILE",
                   help="output-shape config JSON (omit for full default schema)")
    p.add_argument("--out", default=None,
                   metavar="FILE",
                   help="write output here instead of stdout")
    args = p.parse_args()

    if not args.resume and not args.csv:
        p.error("provide at least one --resume and/or --csv file")

    config = None
    if args.config:
        with open(args.config) as f:
            config = json.load(f)

    result = run(csv_files=args.csv, resume_files=args.resume, config=config)

    out = json.dumps(result, indent=2, ensure_ascii=False)

    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w") as f:
            f.write(out)
        n = result["candidate_count"]
        w = len(result["warnings"])
        print(f"✓  {n} candidate(s) written to {args.out}", file=sys.stderr)
        if w:
            print(f"   {w} non-fatal warning(s) — see 'warnings' in output", file=sys.stderr)
    else:
        print(out)


if __name__ == "__main__":
    main()
