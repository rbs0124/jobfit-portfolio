"""
Phase 2: 그래프 구축 실행 스크립트

실행:
  python run_phase2.py
  python run_phase2.py --reset   (기존 그래프 초기화 후 재적재 — v0.2 권장 기본 사용법)

v0.2: --reset 없이 실행하면 이전 실행의 공고 노드가 남고, CO_OCCURS 는 그래프 전체 기준으로
      재계산(rebuild)한다. 기존에는 incremental 모드로 count 가 실행할 때마다 누적(2배)되어
      Phase3 importance_score 가 부풀었음.

산출물: Neo4j DB에 노드/엣지 적재
"""

import argparse
import json
import logging
import os
import pickle
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase2")

from src.phase2.schema import init_schema
from src.phase2.graph_loader import (
    load_skill_nodes,
    load_company_nodes,
    load_job_nodes,
    load_hires_edges,
    load_requires_edges,
    load_prefers_edges,
    load_cooccurs_edges,
    rebuild_cooccurs_from_requires,
    _compute_category_freq_python,
)

from src.common.project_config import get_processed_dir

PROCESSED_DIR = get_processed_dir()
CATEGORIES = ["ML/AI", "Backend", "Frontend", "DevOps", "Data", "Mobile", "Security"]


def get_driver():
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    return GraphDatabase.driver(uri, auth=(user, password))


def _restore_user_skills_from_pg(driver) -> None:
    """
    A4-3 수정: --reset 후 User HAS_SKILL 끊긴 상태를 PG user_skill_presets 에서 복원.
    PG의 default preset(name='default' or 첫 번째 preset)에 저장된 스킬을 Neo4j 에 재연결.
    PG 없거나 preset 없는 user 는 skip (로그만).
    """
    import json as _json
    try:
        from sqlalchemy import text
        from src.api.deps import get_pg_engine
        engine = get_pg_engine()
    except Exception as e:
        logger.warning(f"PG 미연결 — HAS_SKILL 복원 스킵: {e}")
        return

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (user_id)
                   user_id, skills
            FROM user_skill_presets
            ORDER BY user_id, created_at ASC
        """)).all()
    if not rows:
        logger.info("  PG user_skill_presets 비어있음 — 복원할 사용자 0명")
        return

    restored = 0
    with driver.session() as session:
        for user_id, skills_json in rows:
            try:
                skills = _json.loads(skills_json) if isinstance(skills_json, str) else (skills_json or [])
                if not isinstance(skills, list):
                    continue
                session.run("""
                    MATCH (u:User {user_id: $uid})
                    UNWIND $skills AS sn
                    MERGE (sk:Skill {name: sn})
                      ON CREATE SET sk.importance_score = 0.0,
                                    sk.cluster_id = -1,
                                    sk.momentum_score = 0.0
                    MERGE (u)-[:HAS_SKILL]->(sk)
                    MERGE (sk)-[:rev_HAS_SKILL]->(u)
                """, uid=user_id, skills=[str(s) for s in skills])
                restored += 1
            except Exception as e:
                logger.warning(f"  user_id={user_id} 복원 실패: {e}")
    logger.info(f"  HAS_SKILL 복원 완료: {restored}명")


def reset_graph(driver) -> None:
    """
    E11: Job/Skill/Company 초기화, User 노드 보존.
    User 노드는 PostgreSQL 계정과 연동되므로 재적재 시에도 삭제하면 안 됨.
    """
    logger.warning("그래프 초기화 중 (User 노드 보존)...")
    with driver.session() as session:
        session.run("MATCH (n) WHERE NOT n:User DETACH DELETE n")
        # User의 HAS_SKILL 엣지는 적재 후 재연결 필요 — 여기선 정리만
        session.run("MATCH (u:User)-[r:HAS_SKILL]->() DELETE r")
        session.run("MATCH ()-[r:rev_HAS_SKILL]->(u:User) DELETE r")
    logger.info("초기화 완료 (User 노드 보존됨)")


def run(reset: bool = False) -> None:
    # ── 데이터 로드 ────────────────────────────────────────────────────────
    logger.info("Phase 1 결과 로드 중...")
    df = pickle.load(open(PROCESSED_DIR / "jobs_phase1.pkl", "rb"))
    skills = json.load(open(PROCESSED_DIR / "canonical_skills.json", encoding="utf-8"))
    embeddings = np.load(PROCESSED_DIR / "skill_embeddings.npy")
    logger.info(f"공고 {len(df)}건 / canonical 스킬 {len(skills)}개")

    # ── Neo4j 연결 ──────────────────────────────────────────────────────────
    driver = get_driver()
    driver.verify_connectivity()
    logger.info("Neo4j 연결 성공")

    if reset:
        reset_graph(driver)
    else:
        logger.warning(
            "--reset 없이 실행: 이전 실행의 공고/엣지가 남아 있을 수 있음. "
            "데이터셋이 바뀌었다면 반드시 --reset 으로 다시 실행하세요."
        )

    # ── Step 0: 스키마/인덱스 ──────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 0: 스키마 및 인덱스 초기화")
    init_schema(driver)

    # ── Step 1: 노드 적재 ──────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 1: 노드 적재 (Skill → Company → Job)")
    load_skill_nodes(driver, skills, embeddings)
    load_company_nodes(driver, df)
    load_job_nodes(driver, df)

    # ── Step 2: 포워드 엣지 ────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 2: 포워드 엣지 (HIRES, REQUIRES + rev_REQUIRES)")
    load_hires_edges(driver, df)
    load_requires_edges(driver, df)
    load_prefers_edges(driver, df)

    # ── Step 3: CO_OCCURS ──────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 3: CO_OCCURS 엣지 (ON CREATE/ON MATCH 패턴)")
    # E12: reset 시 'full' 모드 — count가 누적되지 않고 이번 df가 진실
    #       incremental 추가 시엔 mode='incremental' 으로 호출
    if reset:
        load_cooccurs_edges(driver, df, mode="full")
    else:
        # v0.2: incremental 누적 금지 — 그래프 전체(REQUIRES|PREFERS) 기준으로 지우고 다시 셈
        rebuild_cooccurs_from_requires(driver)

    # ── Step 4: category_freq 집계 ─────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 4: category_frequency_ratio 집계 → Skill 노드 저장")
    _compute_category_freq_python(driver, CATEGORIES)

    # ── Step 5 (A4-3 수정): --reset 시 User HAS_SKILL PG에서 자동 복원 ─────
    if reset:
        logger.info("=" * 50)
        logger.info("Step 5: User HAS_SKILL 복원 (PG user_skill_presets 기준)")
        try:
            _restore_user_skills_from_pg(driver)
        except Exception as e:
            logger.warning(f"User HAS_SKILL 자동 복원 실패 (수동 재추가 필요): {e}")

    # ── 검증 ───────────────────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("검증 쿼리")
    with driver.session() as session:
        counts = {
            "Skill":      session.run("MATCH (n:Skill)   RETURN count(n) AS c").single()["c"],
            "Company":    session.run("MATCH (n:Company) RETURN count(n) AS c").single()["c"],
            "Job":        session.run("MATCH (n:Job)     RETURN count(n) AS c").single()["c"],
            "REQUIRES":   session.run("MATCH ()-[r:REQUIRES]->()    RETURN count(r) AS c").single()["c"],
            "PREFERS":    session.run("MATCH ()-[r:PREFERS]->()     RETURN count(r) AS c").single()["c"],
            "Job.company NULL": session.run("MATCH (j:Job) WHERE j.company IS NULL OR j.company = '' RETURN count(j) AS c").single()["c"],
            "HIRES":      session.run("MATCH ()-[r:HIRES]->()       RETURN count(r) AS c").single()["c"],
            "CO_OCCURS":  session.run("MATCH ()-[r:CO_OCCURS]->()   RETURN count(r) AS c").single()["c"],
            "rev_REQUIRES": session.run("MATCH ()-[r:rev_REQUIRES]->() RETURN count(r) AS c").single()["c"],
        }
        for k, v in counts.items():
            logger.info(f"  {k:15s}: {v}개")

    driver.close()
    logger.info("=" * 50)
    logger.info("Phase 2 완료")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JobFit Phase 2 그래프 구축")
    parser.add_argument("--reset", action="store_true", help="기존 그래프 초기화 후 재적재")
    args = parser.parse_args()
    run(reset=args.reset)
