"""
Phase 3: GDS 알고리즘 실행 스크립트

실행:
  python run_phase3.py

산출물:
  - Skill.importance_score  (Weighted Degree)
  - Skill.cluster_id        (Louvain, seed=42)
  - config/model_config.json (n_clusters 상수 저장)
"""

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
logger = logging.getLogger("phase3")

from src.phase3.gds_algorithms import (
    drop_graph_if_exists,
    project_cooccurs_graph,
    run_weighted_degree,
    run_louvain,
    save_model_config,
    print_top_skills,
)


def get_driver():
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    return GraphDatabase.driver(uri, auth=(user, password))


def run() -> None:
    driver = get_driver()
    driver.verify_connectivity()
    logger.info("Neo4j 연결 성공")

    # ── Step 1: 기존 투영 정리 ─────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 1: CO_OCCURS 그래프 투영")
    drop_graph_if_exists(driver)
    stats = project_cooccurs_graph(driver)

    # ── Step 2: Weighted Degree ────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 2: Weighted Degree → Skill.importance_score")
    run_weighted_degree(driver)

    # ── Step 3: Louvain ────────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 3: Louvain → Skill.cluster_id (seed=42)")
    louvain_result = run_louvain(driver)
    n_clusters = louvain_result["n_clusters"]

    # ── Step 4: model_config 저장 ──────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 4: model_config.json 저장")
    save_model_config(n_clusters)

    # ── 결과 확인 ──────────────────────────────────────────────────────────
    logger.info("=" * 50)
    print_top_skills(driver)

    driver.close()
    logger.info("=" * 50)
    logger.info(f"Phase 3 완료 — n_clusters={n_clusters}")


if __name__ == "__main__":
    run()
