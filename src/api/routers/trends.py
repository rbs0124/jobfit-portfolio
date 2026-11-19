"""
기능 4: 시장 트렌드
- GET /trends/skills         : 직군 지정 시 국내 공고 비율 상위 (2026-11-20: 화면에서 안 쓰는 /rising·/clusters 삭제)
"""

import logging

from fastapi import APIRouter, Depends, Query

from src.api.deps import neo4j_session
from src.api.routers.jobs import SERVICE_JOB_SOURCE
from src.common.categories import validate_job_category

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/trends", tags=["trends"])


def kr_category_skill_freq(neo4j, category: str, limit: int) -> list[dict]:
    """국내 공고(SERVICE_JOB_SOURCE) 중 해당 직군 공고에서 필수 기술의 등장 비율 상위 `limit`개.

    2026-11-10: Skill.cf_* 속성은 해외 공고 6만 건으로 계산돼 있어 국내 시장과 어긋났다
    (Backend 상위가 Java·JavaScript·Agile). 커리어 멘토(시장 비교·직군 트렌드·로드맵)는
    서비스 노출 기준(국내 공고만)에 맞춰 이 함수로 집계한다. category_freq = 기술 보유 공고 수 / 직군 공고 수.
    """
    result = neo4j.run(
        """
        MATCH (j:Job {source: $src, category: $cat})
        WITH count(j) AS n
        MATCH (j:Job {source: $src, category: $cat})-[:REQUIRES]->(s:Skill)
        WITH s, n, count(DISTINCT j) AS c
        RETURN s.name AS skill,
               s.importance_score AS importance_score,
               s.cluster_id AS cluster_id,
               s.momentum_score AS momentum_score,
               toFloat(c) / n AS category_freq
        ORDER BY c DESC, skill
        LIMIT $limit
        """,
        src=SERVICE_JOB_SOURCE, cat=category, limit=limit,
    )
    return [dict(r) for r in result]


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
        # D11: category_freq (직군 내 등장 비율) 단독으로 정렬 → 직군 특화 스킬이 상위에 오름.
        # 2026-11-10: 국내 공고 기준으로 집계 (kr_category_skill_freq)
        cat = validate_job_category(category)
        skills = kr_category_skill_freq(neo4j, cat, top_n)
        return {"skills": skills, "total": len(skills), "category": cat}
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
