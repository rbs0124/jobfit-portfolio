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
    freeze_louvain,
    apply_frozen_louvain,
    save_model_config,
    print_top_skills,
)


def get_driver():
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    return GraphDatabase.driver(uri, auth=(user, password))


def _frozen_matches_current(driver) -> tuple[bool, dict]:
    """v0.2: louvain_frozen.json 의 스킬 집합이 현재 Neo4j Skill 집합과 같은지."""
    import json
    from src.common.project_config import get_processed_dir
    p = get_processed_dir() / "louvain_frozen.json"
    if not p.exists():
        return False, {}
    with open(p, encoding="utf-8") as f:
        snap = json.load(f)
    with driver.session() as session:
        names = {r["name"] for r in session.run("MATCH (s:Skill) RETURN s.name AS name")}
    return set(snap.get("cluster_id_map", {}).keys()) == names, snap


def run(refreeze: bool = False) -> None:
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
    # v0.2: GDS 2.27 Louvain 은 seed 미지원 → 실행마다 cluster_id 가 달라져 학습 피처가 흔들림.
    #       스킬 집합이 같으면 동결 스냅샷을 재적용하고, 다르거나 --refreeze 면 새로 돌린 뒤 동결.
    ok, snap = (False, {}) if refreeze else _frozen_matches_current(driver)
    if ok:
        logger.info("Step 3: 동결된 Louvain 결과 재적용 (louvain_frozen.json)")
        apply_frozen_louvain(driver)
        n_clusters = int(snap.get("n_clusters", 0))
    else:
        logger.info("Step 3: Louvain 실행 → Skill.cluster_id 후 동결 저장")
        louvain_result = run_louvain(driver)
        n_clusters = louvain_result["n_clusters"]
        freeze_louvain(driver)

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
    import argparse
    parser = argparse.ArgumentParser(description="JobFit Phase 3 GDS")
    parser.add_argument("--refreeze", action="store_true",
                        help="동결 스냅샷 무시하고 Louvain 재실행 후 다시 동결 (데이터 변경 시)")
    args = parser.parse_args()
    run(refreeze=args.refreeze)
