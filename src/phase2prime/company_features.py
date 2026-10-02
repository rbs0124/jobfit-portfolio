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
from src.common.project_config import PROJECT_ROOT

MODEL_CONFIG_PATH = PROJECT_ROOT / "config" / "model_config.json"  # v0.2: 실행 위치와 무관하게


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
            MATCH (c:Company)-[:HIRES]->(j:Job)-[:REQUIRES|PREFERS]->(s:Skill)
            WHERE s.cluster_id IS NOT NULL AND s.cluster_id >= 0
            RETURN c.name AS company, collect(s.cluster_id) AS cluster_ids
            """
        )
        companies = [(r["company"], r["cluster_ids"]) for r in results]

    if not companies:
        logger.warning("Company-Skill 경로 없음 — cluster_vec 계산 불가")
        return 0

    # v0.2: Louvain community id 는 비연속 값(예: 37, 1890)일 수 있음 → 기존 range(n_clusters) 인덱싱은
    #       대부분 회사가 0 벡터가 되는 버그. 등장 id 를 정렬해 0..K-1 로 재번호 (consecutiveIds 적용 후엔 항등).
    distinct = sorted({int(c) for _, ids in companies for c in ids})
    remap = {c: i for i, c in enumerate(distinct)}
    if len(distinct) > n_clusters:
        logger.warning(f"클러스터 id {len(distinct)}종 > n_clusters={n_clusters} — 초과분 잘림. run_phase3.py --refreeze 권장")
    records = []
    for company, cluster_ids in companies:
        counts = Counter(remap[int(c)] for c in cluster_ids)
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
