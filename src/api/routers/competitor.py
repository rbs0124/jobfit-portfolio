"""
기능 6: 경쟁자 비교
- POST /competitor/compare : 동일 직군 사용자 집계 vs 내 스킬
  - 5명 미만 → 국내 직군 공고의 기술 등장 비율로 대체
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from src.api.deps import get_skill_normalizer, neo4j_session  # L2: 공유 캐시
from src.api.routers.trends import kr_category_skill_freq  # 2026-11-10: 국내 공고 기준 시장 집계
from src.common.categories import validate_job_category

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/competitor", tags=["competitor"])

_MIN_USERS = 5  # D13: 30→5 — 졸업작품 규모에서 30명 기준은 항상 market_average로만 fallback됨
# 2026-11-22 커버리지: 상위 30개 개수 비율 → 보유율 가중. 소수만 가진 스킬은 빼고 계산
_COV_MIN_PEERS = 2         # 동료 비교: 동료 1명만 가진 스킬 제외
_COV_MIN_MARKET_FREQ = 0.10  # 공고 비교: 직군 공고 10% 미만에 나오는 스킬 제외


def _coverage(rows: list[dict], user_set: set, source: str) -> tuple[float, list[str], str]:
    """보유율 가중 커버리지(%), 계산에 쓴 스킬, 그 스킬의 기준(화면 문구). 기준을 넘는 스킬이 없으면 상위 스킬 전체."""
    if source == "user_db":
        base = [r for r in rows if r.get("user_count", 0) >= _COV_MIN_PEERS]
        basis = f"동료 {_COV_MIN_PEERS}명 이상이 가진 스킬"
    else:
        base = [r for r in rows if (r.get("frequency") or 0) >= _COV_MIN_MARKET_FREQ]
        basis = f"공고 {round(_COV_MIN_MARKET_FREQ * 100)}% 이상에 나오는 스킬"
    if not base:
        base, basis = rows, ("동료" if source == "user_db" else "시장") + " 상위 스킬"
    total = sum(r.get("frequency") or 0 for r in base)
    have = sum(r.get("frequency") or 0 for r in base if r["skill"] in user_set)
    return (round(have / total * 100, 1) if total else 0.0), [r["skill"] for r in base], basis


def _market_rows(neo4j, category: str) -> list[dict]:
    """직군 공고(국내) 기반 스킬 등장 비율 상위 30개. frequency = 실제 비율(0~1)."""
    return [
        {"skill": r["skill"], "importance_score": r["importance_score"], "frequency": r["category_freq"]}
        for r in kr_category_skill_freq(neo4j, category, 30)
    ]


def _market_benchmark_rows(neo4j, category: str) -> list[dict]:
    """직군 공고 기반 스킬 가중치 (항상 계산 — 동료 풀과 별도 시각화용). 최고값 기준 상대 비중."""
    rows = _market_rows(neo4j, category)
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


def _requester_id(authorization: str | None) -> str:
    """로그인했으면 요청자 user_id (토큰이 없거나 틀리면 빈 문자열 — 이 기능은 로그인 없이도 쓸 수 있다)."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return ""
    from src.api.auth import decode_token
    return (decode_token(authorization.split(" ", 1)[1].strip()) or {}).get("sub", "")


# 2026-11-20: 동료 풀에서 빼는 사람 — 요청자 본인(분석 전에 프로필을 저장해서 자기 스킬이 '동료 보유율'에 섞였음),
# scripts/demo_walkthrough.py 녹화용 임시 계정(demo_시각@example.com). 시연용 예시 지원자(u.sample, scripts/demo_seed.py)는 포함하고 수를 알린다.
_PEER = "u.target_category = $cat AND u.user_id <> $me AND NOT coalesce(u.email, '') STARTS WITH 'demo_'"


@router.post("/compare")
def compare_competitors(
    req: CompetitorRequest,
    neo4j=Depends(neo4j_session),
    authorization: str | None = Header(None),
):
    """
    기능 6: 경쟁자 비교
    - 동일 직군 User들의 스킬 빈도 집계 (본인·녹화용 임시 계정 제외)
    - 5명 미만 → 국내 해당 직군 공고 기반 시장 분포로 대체
    """
    cat = validate_job_category(req.category)
    normalizer = _get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)
    user_set = set(canonical)
    me = _requester_id(authorization)

    rec = neo4j.run(
        f"""
        MATCH (u:User) WHERE {_PEER}
        RETURN count(u) AS cnt, sum(CASE WHEN u.sample THEN 1 ELSE 0 END) AS sample
        """,
        cat=cat, me=me,
    ).single() or {}
    user_count, sample_users = rec.get("cnt", 0) or 0, rec.get("sample", 0) or 0

    if user_count >= _MIN_USERS:
        # 동일 직군 사용자 스킬 빈도 집계
        result = neo4j.run(
            f"""
            MATCH (u:User)-[:HAS_SKILL]->(s:Skill)
            WHERE {_PEER}
            RETURN s.name AS skill,
                   count(u) AS user_count,
                   toFloat(count(u)) / $total AS frequency
            ORDER BY user_count DESC
            LIMIT 30
            """,
            cat=cat, me=me, total=user_count,
        )
        rows = [dict(r) for r in result]
        source = "user_db"
        total_competitors = user_count
    else:
        rows = _market_rows(neo4j, cat)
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

    coverage, coverage_skills, coverage_basis = _coverage(rows, user_set, source)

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
        "sample_users": sample_users if source == "user_db" else 0,
        "my_skills": list(user_set),
        "market_top_skills": my_rank_skills,
        "market_benchmark_skills": market_benchmark_skills,
        "strengths": [s["skill"] for s in strengths],
        "weaknesses": [s["skill"] for s in weaknesses[:10]],
        "unique_skills": unique_skills,
        "coverage_pct": coverage,
        "coverage_skills": coverage_skills,
        "coverage_basis": coverage_basis,
        "note": f"{_MIN_USERS}명 미만으로 국내 공고 분포 사용" if source == "market_average" else None,
    }
