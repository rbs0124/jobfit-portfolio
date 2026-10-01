"""
Phase 2': Company 클러스터 분포 벡터 계산 및 갱신
Phase 3(Louvain) 완료 후 실행 가능.

Company 피처 최종 구성:
  [업종 카테고리 임베딩(20d)] + [규모 구간(4d)] + [공고 수(1d)] + [클러스터 분포(n_clusters d)]
"""

import json
import logging
from collections import Counter
from pathlib import Path

from neo4j import Driver

logger = logging.getLogger(__name__)
MODEL_CONFIG_PATH = Path("config/model_config.json")


def _load_n_clusters() -> int:
    if MODEL_CONFIG_PATH.exists():
        with open(MODEL_CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f).get("n_clusters", 10)
    return 10


def compute_company_cluster_vectors(driver: Driver) -> int:
    """
    각 회사의 HIRES→Job→REQUIRES→Skill 경로에서
    Skill.cluster_id 분포를 집계 → Company.cluster_vec 저장.
    """
    n_clusters = _load_n_clusters()

    with driver.session() as session:
        # 회사별 스킬 cluster_id 목록 조회
        results = session.run(
            """
            MATCH (c:Company)-[:HIRES]->(j:Job)-[:REQUIRES]->(s:Skill)
            WHERE s.cluster_id IS NOT NULL AND s.cluster_id >= 0
            RETURN c.name AS company, collect(s.cluster_id) AS cluster_ids
            """
        )
        companies = [(r["company"], r["cluster_ids"]) for r in results]

    if not companies:
        logger.warning("Company-Skill 경로 없음 — cluster_vec 계산 불가")
        return 0

    records = []
    for company, cluster_ids in companies:
        counts = Counter(cluster_ids)
        total = sum(counts.values()) or 1
        vec = [counts.get(i, 0) / total for i in range(n_clusters)]
        records.append({"name": company, "cluster_vec": vec})

    with driver.session() as session:
        session.run(
            """
            UNWIND $records AS r
            MATCH (c:Company {name: r.name})
            SET c.cluster_vec = r.cluster_vec
            """,
            records=records,
        )

    logger.info(f"Company 클러스터 분포 벡터 저장: {len(records)}개 회사 (n_clusters={n_clusters})")
    return len(records)
