"""
Phase 2 - 그래프 노드/엣지 적재
노드: Company, Job, Skill, User
엣지:
  (Job)-[:REQUIRES {weight:1.0}]->(Skill)
  (Job)-[:PREFERS  {weight:0.5}]->(Skill)    ← v0.2: 'canonical_preferred_skills' 컬럼이 있는 소스(Dice 등)만 생성
  (Company)-[:HIRES]->(Job)
  (Skill)-[:CO_OCCURS {count:n}]->(Skill)    ← ON CREATE/ON MATCH 패턴
  (Skill)-[:rev_REQUIRES]->(Job)             ← PyG 역방향
  (Skill)-[:rev_HAS_SKILL]->(User)           ← PyG 역방향
"""

import logging
import re
from itertools import combinations
from typing import Literal, Optional

import numpy as np
import pandas as pd
from neo4j import Driver

LoadMode = Literal["full", "incremental"]

from src.common.dataset_schema import (
    COMPANY,
    COMPANY_PROFILE,
    COMPANY_SIZE,
    COUNTRY,
    EXPERIENCE,
    JOB_DESCRIPTION,
    JOB_ID,
    JOB_TITLE,
    ROLE,
    SALARY_RANGE,
    WORK_TYPE,
)

logger = logging.getLogger(__name__)


def _as_list(v) -> list:
    return list(v) if isinstance(v, (list, tuple, set)) else []


def _clean_str(v) -> str:
    """NaN/None/'nan' → '' (str(NaN) 이 'nan' 이 되어 '회사명 nan' 이 생기던 문제)."""
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("nan", "none", "null") else s


# ── 회사 규모 구간 binning ───────────────────────────────────────────────────
def _company_size_bucket(size) -> str:
    try:
        n = int(size)
    except (TypeError, ValueError):
        return "Unknown"
    if n < 1000:
        return "Startup"
    if n < 10000:
        return "Mid"
    if n < 50000:
        return "Large"
    return "Enterprise"


def _company_size_vec(bucket: str) -> list[float]:
    """규모 구간 → 4d one-hot"""
    order = ["Startup", "Mid", "Large", "Enterprise"]
    return [1.0 if bucket == b else 0.0 for b in order]


# ── 업종 카테고리 간단 추출 (Company Profile / Job Description에서) ────────
_INDUSTRY_MAP = {
    "technology": "Technology", "software": "Technology", "it ": "Technology",
    "finance": "Finance", "bank": "Finance", "insurance": "Finance",
    "healthcare": "Healthcare", "medical": "Healthcare", "hospital": "Healthcare",
    "retail": "Retail", "ecommerce": "Retail", "e-commerce": "Retail",
    "manufacturing": "Manufacturing", "automotive": "Manufacturing",
    "education": "Education", "university": "Education",
    "consulting": "Consulting", "services": "Consulting",
    "media": "Media", "entertainment": "Media",
    "energy": "Energy", "oil": "Energy",
    "telecom": "Telecom", "telecommunications": "Telecom",
}

_INDUSTRY_PATTERNS = [
    (re.compile(r"\b" + re.escape(k.strip()) + r"\b"), v) for k, v in _INDUSTRY_MAP.items()
]


def _extract_industry(row: pd.Series) -> str:
    """v0.2: 단어 경계 매칭. 기존 부분문자열 매칭은 'it ' 'services' 등이 거의 모든 공고에 걸려 오분류."""
    text = " ".join([
        str(row.get(COMPANY_PROFILE, "")),
        str(row.get(JOB_DESCRIPTION, "")),
    ]).lower()
    for pattern, industry in _INDUSTRY_PATTERNS:
        if pattern.search(text):
            return industry
    return "Other"


# ── 노드 적재 ────────────────────────────────────────────────────────────────

def load_skill_nodes(driver: Driver, canonical_skills: list[str], embeddings: np.ndarray) -> None:
    """Skill 노드 MERGE (name + embedding + 초기값)"""
    records = [
        {
            "name": name,
            "embedding": embeddings[i].tolist(),
            "importance_score": 0.0,
            "cluster_id": -1,
            "momentum_score": 0.0,
        }
        for i, name in enumerate(canonical_skills)
    ]
    with driver.session() as session:
        session.run(
            """
            UNWIND $records AS r
            MERGE (s:Skill {name: r.name})
            SET s.embedding       = r.embedding,
                s.importance_score = r.importance_score,
                s.cluster_id       = r.cluster_id,
                s.momentum_score   = r.momentum_score
            """,
            records=records,
        )
    logger.info(f"Skill 노드 {len(records)}개 적재 완료")


def load_company_nodes(driver: Driver, df: pd.DataFrame) -> None:
    """Company 노드 MERGE"""
    companies = {}
    for _, row in df.iterrows():
        name = str(row.get(COMPANY, "")).strip()
        if not name or name == "nan":
            continue
        if name in companies:
            companies[name]["job_count"] += 1
            continue
        bucket = _company_size_bucket(row.get(COMPANY_SIZE))
        industry = _extract_industry(row)
        companies[name] = {
            "name": name,
            "industry": industry,
            "size_bucket": bucket,
            "size_vec": _company_size_vec(bucket),
            "raw_size": int(row.get(COMPANY_SIZE, 0) or 0),
            "job_count": 1,
        }

    records = list(companies.values())
    with driver.session() as session:
        session.run(
            """
            UNWIND $records AS r
            MERGE (c:Company {name: r.name})
            SET c.industry    = r.industry,
                c.size_bucket = r.size_bucket,
                c.size_vec    = r.size_vec,
                c.raw_size    = r.raw_size,
                c.job_count   = r.job_count
            """,
            records=records,
        )
    logger.info(f"Company 노드 {len(records)}개 적재 완료")


def load_job_nodes(driver: Driver, df: pd.DataFrame, batch_size: int = 2000) -> None:
    """Job 노드 MERGE (배치 처리).

    v0.2 버그 수정: records 에 company 를 넣고도 SET 절에서 빠져 있어 Job.company 가 항상 NULL 이었음.
    → data_builder 의 group key 가 (company × title) 가 아니라 title 만으로 만들어져 그룹 23개로 붕괴.
    source(데이터 출처)도 함께 저장 — 병합 데이터에서 group 기준/분석에 사용.
    """
    records = []
    for _, row in df.iterrows():
        job_id = str(row.get(JOB_ID, "")).strip()
        if not job_id:
            continue
        records.append({
            "job_id": job_id,
            "title": str(row.get(JOB_TITLE, "")),
            "role": str(row.get(ROLE, "")),
            "category": str(row.get("category", "Unknown")),
            "company": _clean_str(row.get(COMPANY, "")),
            "source": _clean_str(row.get("source", "kaggle")) or "kaggle",
            # 2026-10-06: 결측(NaN)이 str() 로 'nan' 문자열이 되어 저장되던 문제 (work_type 77% 등) → _clean_str
            "work_type": _clean_str(row.get(WORK_TYPE, "")),
            "experience": _clean_str(row.get(EXPERIENCE, "")),
            "country": _clean_str(row.get(COUNTRY, "")),
            "salary_range": _clean_str(row.get(SALARY_RANGE, "")),
            "description": _clean_str(row.get(JOB_DESCRIPTION, ""))[:500],
        })

    with driver.session() as session:
        for i in range(0, len(records), batch_size):
            chunk = records[i: i + batch_size]
            session.run(
                """
                UNWIND $records AS r
                MERGE (j:Job {job_id: r.job_id})
                SET j.title        = r.title,
                    j.role         = r.role,
                    j.category     = r.category,
                    j.work_type    = r.work_type,
                    j.experience   = r.experience,
                    j.country      = r.country,
                    j.salary_range = r.salary_range,
                    j.description  = r.description,
                    j.company      = r.company,
                    j.source       = r.source
                """,
                records=chunk,
            )
            logger.info(f"  Job 노드 {min(i + batch_size, len(records))}/{len(records)} 적재 중...")
    logger.info(f"Job 노드 {len(records)}개 적재 완료")


# ── 엣지 적재 ────────────────────────────────────────────────────────────────

def load_hires_edges(driver: Driver, df: pd.DataFrame, batch_size: int = 5000) -> None:
    """(Company)-[:HIRES]->(Job) (배치 처리)"""
    records = [
        {"company": str(row.get(COMPANY, "")), "job_id": str(row.get(JOB_ID, ""))}
        for _, row in df.iterrows()
        if str(row.get(COMPANY, "")).strip() and str(row.get(JOB_ID, "")).strip()
    ]
    with driver.session() as session:
        for i in range(0, len(records), batch_size):
            chunk = records[i: i + batch_size]
            session.run(
                """
                UNWIND $records AS r
                MATCH (c:Company {name: r.company})
                MATCH (j:Job {job_id: r.job_id})
                MERGE (c)-[:HIRES]->(j)
                """,
                records=chunk,
            )
            logger.info(f"  HIRES 엣지 {min(i + batch_size, len(records))}/{len(records)} 적재 중...")
    logger.info(f"HIRES 엣지 {len(records)}개 적재 완료")


def load_requires_edges(driver: Driver, df: pd.DataFrame, batch_size: int = 5000) -> None:
    """
    (Job)-[:REQUIRES {weight:1.0}]->(Skill)  — 'canonical_skills' 컬럼 (필수 스킬)
    동시에 역방향 (Skill)-[:rev_REQUIRES]->(Job) 생성. (배치 처리)
    우대 스킬은 load_prefers_edges 참고.
    """
    records = []
    for _, row in df.iterrows():
        job_id = str(row.get(JOB_ID, "")).strip()
        skills = row.get("canonical_skills", [])
        for skill in skills:
            records.append({"job_id": job_id, "skill": skill})

    with driver.session() as session:
        for i in range(0, len(records), batch_size):
            chunk = records[i: i + batch_size]
            session.run(
                """
                UNWIND $records AS r
                MATCH (j:Job {job_id: r.job_id})
                MATCH (s:Skill {name: r.skill})
                MERGE (j)-[:REQUIRES {weight: 1.0}]->(s)
                MERGE (s)-[:rev_REQUIRES]->(j)
                """,
                records=chunk,
            )
            logger.info(f"  REQUIRES 엣지 {min(i + batch_size, len(records))}/{len(records)} 적재 중...")
    logger.info(f"REQUIRES + rev_REQUIRES 엣지 {len(records)}개 적재 완료")


def load_prefers_edges(driver: Driver, df: pd.DataFrame, batch_size: int = 5000) -> int:
    """
    v0.2: (Job)-[:PREFERS {weight:0.5}]->(Skill)
    'canonical_preferred_skills' 컬럼이 있는 행만 (Dice Optional Skills 등). 필수 스킬과 겹치면 생략.
    역방향 엣지는 만들지 않음 — GNN 은 data_builder 에서 REQUIRES 와 합쳐 메시지 전달에 사용.
    """
    if "canonical_preferred_skills" not in df.columns:
        logger.info("PREFERS: canonical_preferred_skills 컬럼 없음 → 건너뜀")
        return 0
    records = []
    for _, row in df.iterrows():
        job_id = str(row.get(JOB_ID, "")).strip()
        required = set(_as_list(row.get("canonical_skills", [])))
        for skill in _as_list(row.get("canonical_preferred_skills")):
            if skill not in required:
                records.append({"job_id": job_id, "skill": skill})
    with driver.session() as session:
        for i in range(0, len(records), batch_size):
            session.run(
                """
                UNWIND $records AS r
                MATCH (j:Job {job_id: r.job_id})
                MATCH (s:Skill {name: r.skill})
                MERGE (j)-[:PREFERS {weight: 0.5}]->(s)
                """,
                records=records[i: i + batch_size],
            )
    logger.info(f"PREFERS 엣지 {len(records)}개 적재 완료")
    return len(records)


def _posting_skills(row) -> list[str]:
    """CO_OCCURS 계산용: 필수 + 우대 스킬 합집합."""
    req = _as_list(row.get("canonical_skills", []))
    pref = _as_list(row.get("canonical_preferred_skills", []))
    return sorted(set(req) | set(pref))


def load_cooccurs_edges(
    driver: Driver,
    df: pd.DataFrame,
    mode: LoadMode = "full",
) -> None:
    """
    (Skill)-[:CO_OCCURS {count:n}]->(Skill)
    동일 공고에서 함께 등장한 스킬 쌍.

    mode='full'        : ON MATCH 덮어쓰기 → 이번 batch가 진실 (D2 default)
    mode='incremental' : ON MATCH 누적 → 명시적 추가용

    D2 변경: default를 'full' 로 변경. 이전 default 'incremental'은 같은 df로 두 번
    호출 시 count가 2배가 되는 footgun이었다. 누적은 명시적 incremental 요청 시만.
    """
    pair_counts: dict[tuple[str, str], int] = {}
    for _, row in df.iterrows():
        skills = _posting_skills(row)
        for a, b in combinations(skills, 2):
            pair_counts[(a, b)] = pair_counts.get((a, b), 0) + 1

    records = [
        {"skill_a": a, "skill_b": b, "count": cnt}
        for (a, b), cnt in pair_counts.items()
    ]

    on_match = (
        "ON MATCH  SET co.count = r.count"
        if mode == "full"
        else "ON MATCH  SET co.count = co.count + r.count"
    )

    with driver.session() as session:
        session.run(
            f"""
            UNWIND $records AS r
            MATCH (sa:Skill {{name: r.skill_a}})
            MATCH (sb:Skill {{name: r.skill_b}})
            MERGE (sa)-[co:CO_OCCURS]->(sb)
            ON CREATE SET co.count = r.count
            {on_match}
            """,
            records=records,
        )
    logger.info(f"CO_OCCURS 엣지 {len(records)}개 쌍 적재 완료 (mode={mode})")


def wipe_graph(driver: Driver) -> None:
    """
    Phase2가 만드는 모든 노드/엣지 제거. User/Application 등 외부 노드는 건드리지 않음.
    mode='full' 진입 시 호출.
    """
    with driver.session() as session:
        for rel in [
            "REQUIRES", "rev_REQUIRES", "HIRES",
            "CO_OCCURS", "PREREQUISITE", "PREFERS",
        ]:
            session.run(f"MATCH ()-[r:{rel}]->() DELETE r")
        session.run("MATCH (n:Job) DETACH DELETE n")
        session.run("MATCH (n:Company) DETACH DELETE n")
        session.run("MATCH (n:Skill) DETACH DELETE n")
    logger.info("그래프 wipe 완료 (Job/Company/Skill + 관련 엣지)")


def load_all(
    driver: Driver,
    df: pd.DataFrame,
    canonical_skills: list[str],
    skill_embeddings: np.ndarray,
    *,
    mode: LoadMode = "full",
    job_batch: int = 2000,
    edge_batch: int = 5000,
) -> None:
    """
    Phase 2 전체 적재 오케스트레이션.

    mode='full'        : wipe 후 전체 재적재 (재실행 안전)
    mode='incremental' : 기존 그래프에 추가만 (한국 데이터 증분 추가용)

    호출자가 단일 함수만 알면 되도록 oneshot. 기존 개별 함수도 그대로 노출됨.
    """
    logger.info(f"=== Phase 2 load_all 시작 (mode={mode}) ===")
    if mode == "full":
        wipe_graph(driver)

    load_skill_nodes(driver, canonical_skills, skill_embeddings)
    load_company_nodes(driver, df)
    load_job_nodes(driver, df, batch_size=job_batch)
    load_hires_edges(driver, df, batch_size=edge_batch)
    load_requires_edges(driver, df, batch_size=edge_batch)
    load_prefers_edges(driver, df, batch_size=edge_batch)
    load_cooccurs_edges(driver, df, mode=mode)
    logger.info(f"=== Phase 2 load_all 완료 (mode={mode}) ===")


def rebuild_cooccurs_from_requires(driver: Driver, batch: int = 400) -> None:
    """
    Neo4j에 이미 있는 (Job)-[:REQUIRES]->(Skill)만으로 CO_OCCURS 재생성.
    동일 공고에서 함께 요구된 스킬 쌍을 세어 적재한다 (Phase2 load_cooccurs_edges와 동일 의미).

    bulk_seed_demo_graph 등 DataFrame 없이 그래프만 채운 뒤 Why(/explain) · GDS용으로 필요.
    """
    from itertools import combinations

    with driver.session() as session:
        session.run("MATCH ()-[r:CO_OCCURS]->() DELETE r")
        rows = session.run(
            """
            MATCH (j:Job)-[:REQUIRES|PREFERS]->(s:Skill)
            RETURN j.job_id AS job_id, collect(DISTINCT s.name) AS skills
            """
        )
        pair_counts: dict[tuple[str, str], int] = {}
        for rec in rows:
            skills = sorted({x for x in (rec["skills"] or []) if x})
            for a, b in combinations(skills, 2):
                pair_counts[(a, b)] = pair_counts.get((a, b), 0) + 1

    records = [
        {"skill_a": a, "skill_b": b, "count": cnt}
        for (a, b), cnt in pair_counts.items()
    ]
    if not records:
        logger.warning("CO_OCCURS 재구성: REQUIRES가 없거나 공고당 스킬이 1개뿐")
        return

    with driver.session() as session:
        for i in range(0, len(records), batch):
            chunk = records[i : i + batch]
            session.run(
                """
                UNWIND $records AS r
                MATCH (sa:Skill {name: r.skill_a})
                MATCH (sb:Skill {name: r.skill_b})
                MERGE (sa)-[co:CO_OCCURS]->(sb)
                SET co.count = r.count
                """,
                records=chunk,
            )
    logger.info(f"CO_OCCURS 재구성 완료 ({len(records)}쌍)")


def compute_category_freq(driver: Driver) -> None:
    """Phase 2 완료 후 Skill category_freq 집계. Python으로 직접 처리."""
    categories = ["ML/AI", "Backend", "Frontend", "DevOps", "Data", "Mobile", "Security"]
    _compute_category_freq_python(driver, categories)


def _compute_category_freq_python(driver: Driver, categories: list[str]) -> None:
    """
    category_freq를 개별 속성으로 저장.
    (Neo4j는 Map 타입 속성 미지원 → cf_Backend, cf_ML_AI 형태로 분리)
    나중에 Python에서 읽을 때: {cat: s.get(f'cf_{cat}', 0.0) for cat in categories}
    """
    with driver.session() as session:
        # 모든 스킬에 초기값 0.0 설정
        prop_init = {f"cf_{cat.replace('/', '_')}": 0.0 for cat in categories}
        set_clause = ", ".join(f"s.`cf_{cat.replace('/', '_')}` = 0.0" for cat in categories)
        session.run(f"MATCH (s:Skill) SET {set_clause}")

        for cat in categories:
            prop_key = f"cf_{cat.replace('/', '_')}"

            total_res = session.run(
                "MATCH (j:Job {category: $cat}) RETURN count(DISTINCT j) AS total",
                cat=cat,
            )
            total = total_res.single()["total"]
            if total == 0:
                continue

            skill_res = session.run(
                """
                MATCH (j:Job {category: $cat})-[:REQUIRES|PREFERS]->(s:Skill)
                RETURN s.name AS skill, count(DISTINCT j) AS cnt
                """,
                cat=cat,
            )
            records = [
                {"name": r["skill"], "ratio": r["cnt"] / total}
                for r in skill_res
            ]
            if not records:
                continue

            session.run(
                f"""
                UNWIND $records AS r
                MATCH (s:Skill {{name: r.name}})
                SET s.`{prop_key}` = r.ratio
                """,
                records=records,
            )
            logger.info(f"  {cat}: {len(records)}개 스킬 category_freq 저장")

    logger.info("category_freq 저장 완료 (속성명: cf_Backend, cf_ML_AI, ...)")
