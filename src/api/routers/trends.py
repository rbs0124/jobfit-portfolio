"""
기능 4: 시장 트렌드
- GET /trends/skills         : 중요도 상위 스킬 + 클러스터 분포
- GET /trends/rising         : momentum_score 상위 (Rising Skills)
- GET /trends/clusters       : Louvain 클러스터별 대표 스킬
"""

import logging

from fastapi import APIRouter, Depends, Query

from src.api.deps import neo4j_session
from src.common.categories import category_freq_property, validate_job_category

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/trends", tags=["trends"])


@router.get("/skills")
def top_skills(
    neo4j=Depends(neo4j_session),
    top_n: int = Query(20, ge=1, le=100),
    category: str | None = Query(None),
):
    """
    Weighted Degree 기반 상위 스킬.
    category 파라미터로 특정 직군 필터링 가능.
    """
    if category:
        cat = validate_job_category(category)
        cat_key = category_freq_property(cat)
        # D11: importance_score × cf 제거 — 둘 다 빈도 기반이라 frequency² 편향 발생.
        # category_freq (직군 내 등장 비율) 단독으로 정렬 → 직군 특화 스킬이 상위에 오름.
        result = neo4j.run(
            """
            MATCH (s:Skill)
            WHERE s.importance_score IS NOT NULL
              AND s[$cat_key] IS NOT NULL
            RETURN s.name AS skill,
                   s.importance_score AS importance_score,
                   s.cluster_id AS cluster_id,
                   s.momentum_score AS momentum_score,
                   s[$cat_key] AS category_freq
            ORDER BY s[$cat_key] DESC
            LIMIT $n
            """,
            cat_key=cat_key,
            n=top_n,
        )
        category = cat
    else:
        result = neo4j.run(
            """
            MATCH (s:Skill)
            WHERE s.importance_score IS NOT NULL
            RETURN s.name AS skill,
                   s.importance_score AS importance_score,
                   s.cluster_id AS cluster_id,
                   s.momentum_score AS momentum_score
            ORDER BY s.importance_score DESC
            LIMIT $n
            """,
            n=top_n,
        )

    skills = [dict(r) for r in result]
    return {"skills": skills, "total": len(skills), "category": category}


@router.get("/rising")
def rising_skills(
    neo4j=Depends(neo4j_session),
    top_n: int = Query(15, ge=1, le=50),
):
    """
    momentum_score 상위 Rising Skills.
    momentum_score는 APScheduler pytrends 배치로 갱신됨.
    """
    result = neo4j.run(
        """
        MATCH (s:Skill)
        WHERE s.momentum_score IS NOT NULL AND s.momentum_score > 0
        RETURN s.name AS skill,
               s.momentum_score AS momentum_score,
               s.importance_score AS importance_score,
               s.cluster_id AS cluster_id
        ORDER BY s.momentum_score DESC
        LIMIT $n
        """,
        n=top_n,
    )
    skills = [dict(r) for r in result]

    # momentum_score가 없으면 importance_score 기준 fallback
    if not skills:
        result = neo4j.run(
            """
            MATCH (s:Skill)
            WHERE s.importance_score IS NOT NULL
            RETURN s.name AS skill,
                   s.importance_score AS importance_score,
                   0.0 AS momentum_score,
                   s.cluster_id AS cluster_id
            ORDER BY s.importance_score DESC
            LIMIT $n
            """,
            n=top_n,
        )
        skills = [dict(r) for r in result]
        return {"skills": skills, "note": "momentum_score 미갱신 — importance_score 기준 표시"}

    return {"skills": skills}


@router.get("/clusters")
def skill_clusters(
    neo4j=Depends(neo4j_session),
    top_per_cluster: int = Query(5, ge=1, le=20),
):
    """
    Louvain 클러스터별 대표 스킬 (importance_score 상위).
    """
    result = neo4j.run(
        """
        MATCH (s:Skill)
        WHERE s.cluster_id IS NOT NULL AND s.importance_score IS NOT NULL
        WITH s.cluster_id AS cluster, s.name AS skill, s.importance_score AS score
        ORDER BY cluster, score DESC
        WITH cluster, collect({skill: skill, score: score})[..$k] AS top_skills
        RETURN cluster, top_skills
        ORDER BY cluster
        """,
        k=top_per_cluster,
    )

    clusters = []
    for r in result:
        clusters.append({
            "cluster_id": r["cluster"],
            "skills": r["top_skills"],
        })

    return {"clusters": clusters, "total_clusters": len(clusters)}
