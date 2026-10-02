"""
v0.2: 새 데이터셋 컬럼 확인 도우미 — config/sources.json 의 columns 매핑을 맞추기 전에 실행.

  python scripts/inspect_dataset.py data/raw/dice/dice_com_jobs.csv
  python scripts/inspect_dataset.py data/raw/linkedin/postings.csv --rows 5

출력: 컬럼 목록 + 결측률 + 예시 값, 그리고 내부 스키마 후보 추정.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.phase1.sources import _read_table  # noqa: E402

HINTS = {
    "job_id": ["id", "jobid", "job_id", "uniq_id", "job_link"],
    "job_title": ["title", "jobtitle", "job_title", "position"],
    "company": ["company", "companyname", "company_name", "employer"],
    "skills": ["skill", "tags", "mandatory", "required"],
    "preferred_skills": ["optional", "preferred", "nice"],
    "job_description": ["description", "summary", "jobdescription"],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--rows", type=int, default=3)
    a = ap.parse_args()
    df = _read_table(Path(a.path))
    print(f"행 {len(df)} / 컬럼 {len(df.columns)}")
    for c in df.columns:
        s = df[c]
        ex = s.dropna().astype(str).head(1).tolist()
        print(f"  - {c!r:40s} 결측 {s.isna().mean():6.1%}  예: {ex[0][:90] if ex else ''}")
    print("\n내부 스키마 후보 (config/sources.json columns 에 넣을 값):")
    for internal, keys in HINTS.items():
        cands = [c for c in df.columns if any(k in c.lower().replace(' ', '').replace('_', '') for k in keys)]
        print(f"  {internal:18s} ← {cands}")
    print("\n샘플 행:")
    with pd.option_context("display.max_colwidth", 80, "display.width", 200):
        print(df.head(a.rows).T)


if __name__ == "__main__":
    main()
