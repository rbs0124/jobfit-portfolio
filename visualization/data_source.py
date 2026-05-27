"""Neo4j / pkl 읽기 전용 — visualization 스크립트 공용."""

from __future__ import annotations

import os
import pickle
import sys
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

VIS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = VIS_DIR.parent

ROOT_LABEL = "JobFit Career Platform"

QUERY_CATEGORY = """
MATCH (j:Job)-[:REQUIRES]->(s:Skill)
RETURN coalesce(j.category, 'Unknown') AS category,
       j.job_id AS job_id,
       coalesce(j.title, j.job_id) AS title,
       coalesce(j.company_name, j.company, '') AS company,
       s.name AS skill
ORDER BY category, title, skill
"""

QUERY_CATEGORY_LIMITED = """
MATCH (j:Job)-[:REQUIRES]->(s:Skill)
WITH j, collect(DISTINCT s.name) AS skills
ORDER BY j.category, j.title
LIMIT $max_jobs
UNWIND skills[0..$max_skills] AS skill
RETURN coalesce(j.category, 'Unknown') AS category,
       j.job_id AS job_id,
       coalesce(j.title, j.job_id) AS title,
       coalesce(j.company_name, j.company, '') AS company,
       skill AS skill
"""

QUERY_COMPANY = """
MATCH (c:Company)-[:HIRES]->(j:Job)-[:REQUIRES]->(s:Skill)
RETURN coalesce(c.name, 'Unknown') AS company,
       j.job_id AS job_id,
       coalesce(j.title, j.job_id) AS title,
       coalesce(j.category, '') AS category,
       s.name AS skill
ORDER BY company, title, skill
"""

# 방사형 전용: HIRES 없는 공고도 포함 (전체 REQUIRES)
QUERY_RADIAL_ALL = """
MATCH (j:Job)-[:REQUIRES]->(s:Skill)
OPTIONAL MATCH (c:Company)-[:HIRES]->(j)
RETURN coalesce(c.name, '미분류') AS company,
       j.job_id AS job_id,
       coalesce(j.title, j.job_id) AS title,
       coalesce(j.category, '') AS category,
       s.name AS skill
ORDER BY company, title, skill
"""

QUERY_COMPANY_LIMITED = """
MATCH (c:Company)-[:HIRES]->(j:Job)-[:REQUIRES]->(s:Skill)
WITH c, j, collect(DISTINCT s.name) AS skills
ORDER BY c.name, j.title
LIMIT $max_jobs
UNWIND skills[0..$max_skills] AS skill
RETURN coalesce(c.name, 'Unknown') AS company,
       j.job_id AS job_id,
       coalesce(j.title, j.job_id) AS title,
       coalesce(j.category, '') AS category,
       skill AS skill
"""


def load_neo4j_env() -> tuple[str, str, str]:
    load_dotenv(PROJECT_ROOT / ".env")
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    if not password:
        print("NEO4J_PASSWORD가 .env에 없습니다.", file=sys.stderr)
        sys.exit(1)
    return uri, user, password


def job_label(title: str, company: str, job_id: str, max_len: int = 48) -> str:
    base = (title or "").strip() or job_id
    if company and str(company).strip():
        base = f"{base} ({str(company).strip()})"
    if len(base) > max_len:
        return base[: max_len - 1] + "…"
    return base


def fetch_rows_from_neo4j(
    mode: str,
    timeout_sec: float = 15.0,
    max_jobs: int = 0,
    max_skills_per_job: int = 0,
) -> list[dict]:
    uri, user, password = load_neo4j_env()
    use_limit = max_jobs > 0 or max_skills_per_job > 0
    if mode == "company":
        query = QUERY_COMPANY_LIMITED if use_limit else QUERY_COMPANY
    else:
        query = QUERY_CATEGORY_LIMITED if use_limit else QUERY_CATEGORY

    params = {}
    if use_limit:
        params = {
            "max_jobs": max_jobs if max_jobs > 0 else 10_000,
            "max_skills": max_skills_per_job if max_skills_per_job > 0 else 50,
        }

    driver = GraphDatabase.driver(
        uri, auth=(user, password), connection_timeout=timeout_sec
    )
    try:
        driver.verify_connectivity()
        with driver.session() as session:
            return [dict(r) for r in session.run(query, **params)]
    finally:
        driver.close()


def fetch_rows_from_pkl(mode: str) -> list[dict]:
    import pandas as pd

    pkl_path = PROJECT_ROOT / "data" / "processed" / "jobs_phase1.pkl"
    if not pkl_path.exists():
        raise FileNotFoundError(f"오프라인 파일 없음: {pkl_path}")

    try:
        df = pd.read_pickle(pkl_path)
    except Exception:
        with open(pkl_path, "rb") as f:
            df = pickle.load(f)

    rows = []
    for _, row in df.iterrows():
        skills = row.get("canonical_skills") or row.get("skill_list") or []
        job_id = str(row.get("job_id", row.get("Job Id", "")))
        title = str(row.get("job_title", row.get("Job Title", job_id)))
        company = str(row.get("company", row.get("Company", "")))
        category = str(row.get("category", "Unknown"))
        for skill in skills:
            rec = {
                "job_id": job_id,
                "title": title,
                "company": company,
                "category": category,
                "skill": str(skill),
            }
            if mode == "company":
                rec["company"] = company or "Unknown"
            rows.append(rec)
    return rows


def sample_rows(
    rows: list[dict], max_jobs: int, max_skills_per_job: int
) -> list[dict]:
    if max_jobs <= 0 and max_skills_per_job <= 0:
        return rows
    by_job: dict[str, list[dict]] = {}
    for r in rows:
        jid = str(r.get("job_id", ""))
        if jid:
            by_job.setdefault(jid, []).append(r)
    job_ids = list(by_job.keys())
    if max_jobs > 0:
        job_ids = job_ids[:max_jobs]
    out = []
    for jid in job_ids:
        chunk = by_job[jid]
        if max_skills_per_job > 0:
            chunk = chunk[:max_skills_per_job]
        out.extend(chunk)
    return out


def fetch_rows_radial_all(
    offline: bool = False,
    max_jobs: int = 0,
    max_skills_per_job: int = 0,
) -> list[dict]:
    """JobFit → 회사 → 직무(공고) → 스택 전체 적재용."""
    if offline:
        print("오프라인 모드: data/processed/jobs_phase1.pkl 사용")
        rows = fetch_rows_from_pkl("company")
    else:
        print("Neo4j 전체 조회 (회사→공고→스킬)...")
        uri, user, password = load_neo4j_env()
        driver = GraphDatabase.driver(
            uri, auth=(user, password), connection_timeout=60.0
        )
        try:
            driver.verify_connectivity()
            with driver.session() as session:
                rows = [dict(r) for r in session.run(QUERY_RADIAL_ALL)]
        finally:
            driver.close()
    if max_jobs > 0 or max_skills_per_job > 0:
        rows = sample_rows(rows, max_jobs, max_skills_per_job)
    return rows


def fetch_rows(
    mode: str,
    offline: bool,
    max_jobs: int = 0,
    max_skills_per_job: int = 0,
) -> list[dict]:
    if offline:
        print("오프라인 모드: data/processed/jobs_phase1.pkl 사용")
        rows = fetch_rows_from_pkl(mode)
        if max_jobs > 0 or max_skills_per_job > 0:
            rows = sample_rows(rows, max_jobs, max_skills_per_job)
        return rows
    print("Neo4j 읽기 전용 조회 중...")
    return fetch_rows_from_neo4j(
        mode, max_jobs=max_jobs, max_skills_per_job=max_skills_per_job
    )
