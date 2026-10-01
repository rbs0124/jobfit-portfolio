"""
기능 6: 경쟁자 비교
- POST /competitor/compare : 동일 직군 사용자 집계 vs 내 스킬
  - 30명 미만 → 시장 평균(importance_score) 대체
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from src.api.deps import get_skill_normalizer, neo4j_session  # L2: 공유 캐시
from src.common.categories import category_freq_property, validate_job_category

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/competitor", tags=["competitor"])

_MIN_USERS = 5  # D13: 30→5 — 졸업작품 규모에서 30명 기준은 항상 market_average로만 fallback됨


def _market_benchmark_rows(neo4j, category: str) -> list[dict]:
    """직군 공고 기반 스킬 가중치 (항상 계산 — 동료 풀과 별도 시각화용)."""
    cat_key = category_freq_property(category)
    result = neo4j.run(
        """
        MATCH (s:Skill)
        WHERE s.importance_score IS NOT NULL
          AND s[$cat_key] IS NOT NULL AND s[$cat_key] > 0
        RETURN s.name AS skill,
               s.importance_score AS importance_score,
               s[$cat_key] AS frequency
        ORDER BY s[$cat_key] DESC
        LIMIT 30
        """,
        cat_key=cat_key,
    )
    rows = [dict(r) for r in result]
    max_f = max((float(r.get("frequency") or 0) for r in rows), default=1.0) or 1.0
    return [
        {
            "skill": r["skill"],
            "frequency": round(float(r.get("frequency") or 0) / max_f, 4),
        }
        for r in rows
    ]


# L2: _get_normalizer는 deps.get_skill_normalizer 의 alias
_get_normalizer = get_skill_normalizer


class CompetitorRequest(BaseModel):
    skills: list[str]
    category: str  # ML/AI, Backend, Frontend, DevOps, Data, Mobile, Security


@router.post("/compare")
def compare_competitors(
    req: CompetitorRequest,
    neo4j=Depends(neo4j_session),
):
    """
    기능 6: 경쟁자 비교
    - 동일 직군 User들의 스킬 빈도 집계
    - 30명 미만 → 해당 직군 공고 기반 시장 평균으로 대체
    """
    cat = validate_job_category(req.category)
    normalizer = _get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)
    user_set = set(canonical)

    count_result = neo4j.run(
        """
        MATCH (u:User)
        WHERE u.target_category = $cat
        RETURN count(u) AS cnt
        """,
        cat=cat,
    )
    user_count = (count_result.single() or {}).get("cnt", 0)

    if user_count >= _MIN_USERS:
        # 동일 직군 사용자 스킬 빈도 집계
        result = neo4j.run(
            """
            MATCH (u:User)-[:HAS_SKILL]->(s:Skill)
            WHERE u.target_category = $cat
            RETURN s.name AS skill,
                   count(u) AS user_count,
                   toFloat(count(u)) / $total AS frequency
            ORDER BY user_count DESC
            LIMIT 30
            """,
            cat=cat, total=user_count,
        )
        rows = [dict(r) for r in result]
        source = "user_db"
        total_competitors = user_count
    else:
        cat_key = category_freq_property(cat)
        result = neo4j.run(
            """
            MATCH (s:Skill)
            WHERE s.importance_score IS NOT NULL
              AND s[$cat_key] IS NOT NULL AND s[$cat_key] > 0
            RETURN s.name AS skill,
                   s.importance_score AS importance_score,
                   s[$cat_key] AS frequency
            ORDER BY s[$cat_key] DESC
            LIMIT 30
            """,
            cat_key=cat_key,
        )
        rows = [dict(r) for r in result]
        source = "market_average"
        total_competitors = user_count

    # 내 스킬 vs 시장/경쟁자 비교
    market_skills = {r["skill"] for r in rows}
    my_rank_skills = []

    for r in rows:
        skill = r["skill"]
        my_rank_skills.append({
            "skill": skill,
            "frequency": round(r.get("frequency", 0.0), 3),
            "i_have": skill in user_set,
        })

    strengths = [s for s in my_rank_skills if s["i_have"]]
    weaknesses = [s for s in my_rank_skills if not s["i_have"]]

    # 나만 가진 스킬 (시장에 없는)
    unique_skills = list(user_set - market_skills)

    coverage = round(len(user_set & market_skills) / max(len(market_skills), 1) * 100, 1)

    # 공고 기준 벤치마크 (동료 풀과 동시 비교 차트용, 항상 포함)
    mb_raw = _market_benchmark_rows(neo4j, cat)
    market_benchmark_skills = [
        {
            "skill": r["skill"],
            "frequency": r["frequency"],
            "i_have": r["skill"] in user_set,
        }
        for r in mb_raw
    ]

    return {
        "category": cat,
        "source": source,
        "total_competitors": total_competitors,
        "my_skills": list(user_set),
        "market_top_skills": my_rank_skills,
        "market_benchmark_skills": market_benchmark_skills,
        "strengths": [s["skill"] for s in strengths],
        "weaknesses": [s["skill"] for s in weaknesses[:10]],
        "unique_skills": unique_skills,
        "coverage_pct": coverage,
        "note": "30명 미만으로 시장 평균 사용" if source == "market_average" else None,
    }
