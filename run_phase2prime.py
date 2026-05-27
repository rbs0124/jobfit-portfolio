"""
Phase 2': PREREQUISITE 구축 + Company 클러스터 피처

실행:
  python run_phase2prime.py              (동시출현 비대칭 조건확률만 — 기본)
  python run_phase2prime.py --with-llm   (동시출현 + Gemini LLM 보강)
"""

import argparse
import logging
import os

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase2prime")

from src.phase2prime.prerequisite_builder import (
    build_prerequisite_cooccurrence,
    build_prerequisite_llm,
    detect_and_mark_cycles,
    save_prerequisite_directed,
)
from src.phase2prime.company_features import compute_company_cluster_vectors


def get_driver():
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    return GraphDatabase.driver(uri, auth=(user, password))


def run(use_llm: bool = True) -> None:
    api_key = os.getenv("GEMINI_API_KEY", "")
    if use_llm and not api_key:
        logger.warning("GEMINI_API_KEY 없음 → Heuristic 모드로 전환")
        use_llm = False

    driver = get_driver()
    driver.verify_connectivity()
    logger.info("Neo4j 연결 성공")

    # ── Phase A: 동시출현 비대칭 조건확률 (주 신호, 데이터 네이티브) ─────────
    logger.info("=" * 50)
    logger.info("Phase A: 동시출현 비대칭 조건확률 PREREQUISITE 추론")
    directed = build_prerequisite_cooccurrence(driver)

    # ── Phase B(옵션): LLM 보강 — 동시출현이 못 잡은 쌍만 ────────────────────
    if use_llm:
        logger.info("=" * 50)
        logger.info("Phase B: Gemini LLM 보강 (동시출현 미커버 쌍만)")
        llm_pairs = build_prerequisite_llm(driver, api_key)
        added = 0
        for (frm, to) in llm_pairs:
            if (frm, to) in directed or (to, frm) in directed:
                continue
            directed[(frm, to)] = {"confidence": 0.5, "support": 0, "source": "llm"}
            added += 1
        logger.info(f"  LLM 신규 보강: {added}개")
    else:
        logger.info("LLM 보강 스킵 (--with-llm 으로 활성화)")

    if not directed:
        logger.warning("PREREQUISITE 쌍이 0개입니다. REQUIRES 데이터/스킬 수를 확인하세요.")
    else:
        # ── Phase C: 사이클 감지 → parallel:true 마킹 ───────────────────────
        logger.info("=" * 50)
        logger.info("Phase C: 사이클 감지 → parallel:true 마킹")
        as_pairs = {edge: meta.get("source", "cooccurrence") for edge, meta in directed.items()}
        parallel_edges = detect_and_mark_cycles(as_pairs, driver)

        # ── 저장 ──────────────────────────────────────────────────────────
        logger.info("=" * 50)
        logger.info("PREREQUISITE 엣지 Neo4j 저장")
        saved = save_prerequisite_directed(driver, directed, parallel_edges)

    # ── Company 클러스터 피처 ──────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Company 클러스터 분포 벡터 계산 (Phase 3 결과 활용)")
    compute_company_cluster_vectors(driver)

    # ── 검증 ──────────────────────────────────────────────────────────────
    logger.info("=" * 50)
    with driver.session() as session:
        prereq_total = session.run(
            "MATCH ()-[r:PREREQUISITE]->() RETURN count(r) AS c"
        ).single()["c"]
        prereq_parallel = session.run(
            "MATCH ()-[r:PREREQUISITE {parallel:true}]->() RETURN count(r) AS c"
        ).single()["c"]
        cooccur_count = session.run(
            "MATCH ()-[r:PREREQUISITE {source:'cooccurrence'}]->() RETURN count(r) AS c"
        ).single()["c"]
        llm_count = session.run(
            "MATCH ()-[r:PREREQUISITE {source:'llm'}]->() RETURN count(r) AS c"
        ).single()["c"]
        company_vec = session.run(
            "MATCH (c:Company) WHERE c.cluster_vec IS NOT NULL RETURN count(c) AS c"
        ).single()["c"]

    logger.info(f"  PREREQUISITE 전체  : {prereq_total}개")
    logger.info(f"  └ 동시출현         : {cooccur_count}개")
    logger.info(f"  └ LLM 보강         : {llm_count}개")
    logger.info(f"  └ parallel:true    : {prereq_parallel}개")
    logger.info(f"  Company cluster_vec: {company_vec}개 회사")

    driver.close()
    logger.info("=" * 50)
    logger.info("Phase 2' 완료")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JobFit Phase 2' PREREQUISITE + Company 피처")
    parser.add_argument(
        "--with-llm",
        action="store_true",
        help="동시출현 결과에 Gemini LLM 보강 추가 (기본: 동시출현만)",
    )
    args = parser.parse_args()
    run(use_llm=args.with_llm)
