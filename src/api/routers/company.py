"""
기능 5: 희망 기업 분석
- GET  /company/list              : 기업 목록
- POST /company/analyze           : 기업 기준 Gap + 로드맵 시작 (비동기 task_id 반환)
- GET  /company/{company_name}/jobs : 기업 공고 목록
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel

from src.api.deps import get_skill_normalizer, neo4j_session  # L2: 공유 캐시
from src.api.routers.jobs import SERVICE_JOB_SOURCE  # 2026-11-07: 국내 수집 공고만 분석·노출

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/company", tags=["company"])

_get_normalizer = get_skill_normalizer

# 2026-11-12: 실제 기업이 아닌 묶음 이름(일본 근무 공고 69건)은 기업 목록에서만 뺀다. 추천 대상에는 남는다.
NOT_A_COMPANY = ["원티드_일본 현지 채용"]


@router.get("/list")
def list_companies(
    neo4j=Depends(neo4j_session),
    q: str | None = Query(None, description="기업명 검색"),
    limit: int = Query(30, ge=1, le=100),
):
    """기업 목록 (검색 포함)."""
    if q:
        result = neo4j.run(
            """
            MATCH (c:Company)-[:HIRES]->(:Job {source: $src})
            WHERE toLower(c.name) CONTAINS toLower($q) AND NOT c.name IN $exclude
            WITH DISTINCT c
            RETURN c.name AS name,
                   COUNT { (c)-[:HIRES]->(:Job {source: $src}) } AS job_count
            ORDER BY job_count DESC, name
            LIMIT $limit
            """,
            q=q, limit=limit, src=SERVICE_JOB_SOURCE, exclude=NOT_A_COMPANY,
        )
    else:
        result = neo4j.run(
            """
            MATCH (c:Company)-[:HIRES]->(:Job {source: $src})
            WHERE NOT c.name IN $exclude
            WITH DISTINCT c
            RETURN c.name AS name,
                   COUNT { (c)-[:HIRES]->(:Job {source: $src}) } AS job_count
            ORDER BY job_count DESC, name
            LIMIT $limit
            """,
            limit=limit, src=SERVICE_JOB_SOURCE, exclude=NOT_A_COMPANY,
        )
    companies = [dict(r) for r in result]
    return {"companies": companies}


@router.get("/{company_name}/jobs")
def company_jobs(
    company_name: str,
    neo4j=Depends(neo4j_session),
    category: str | None = Query(None),
):
    """특정 기업의 공고 목록 + 필요 스킬."""
    query = """
        MATCH (c:Company {name: $name})-[:HIRES]->(j:Job {source: $src})-[:REQUIRES|PREFERS]->(s:Skill)
        WITH j, collect(s.name) AS skills
        WHERE $cat IS NULL OR j.category = $cat
        RETURN j.job_id AS job_id, j.title AS title,
               j.category AS category, skills
        ORDER BY j.title
    """
    result = neo4j.run(query, name=company_name, cat=category, src=SERVICE_JOB_SOURCE)
    jobs = [dict(r) for r in result]
    if not jobs:
        raise HTTPException(status_code=404, detail=f"'{company_name}' 기업을 찾을 수 없거나 공고가 없습니다")
    return {"company": company_name, "jobs": jobs}


class CompanyAnalyzeRequest(BaseModel):
    skills: list[str]
    company_name: str
    job_id: str | None = None  # 2026-11-21: 화면은 공고 하나를 골라 분석 (이전: 기업 공고 전체 — 직군이 섞임). 없으면 전체


@router.post("/analyze")
def analyze_company(
    req: CompanyAnalyzeRequest,
    background_tasks: BackgroundTasks,
    neo4j=Depends(neo4j_session),
):
    # C10 수정: async def → def. 본문이 동기 neo4j.run()을 호출하므로
    # async def로 두면 이벤트 루프를 블로킹한다. FastAPI는 def 라우터를
    # threadpool에서 실행하므로 동시 요청이 직렬화되지 않는다.
    """
    기능 5: 희망 기업 분석
    1. 해당 기업 공고들의 스킬 집계
    2. Gap Analysis (사용자 스킬 vs 기업 요구 스킬)
    3. 로드맵 생성 (비동기) — task_id 반환
    """
    import os
    normalizer = _get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)
    user_set = set(canonical)

    # 기업(또는 공고 하나) 요구 스킬 집계. required = 한 공고라도 필수(REQUIRES)로 요구
    result = neo4j.run(
        """
        MATCH (c:Company {name: $name})-[:HIRES]->(j:Job {source: $src})-[r:REQUIRES|PREFERS]->(s:Skill)
        WHERE $jid IS NULL OR j.job_id = $jid
        RETURN s.name AS skill,
               s.importance_score AS importance,
               count(DISTINCT j) AS job_count,
               max(CASE type(r) WHEN 'REQUIRES' THEN 1 ELSE 0 END) = 1 AS required
        ORDER BY job_count DESC, importance DESC
        """,
        name=req.company_name, src=SERVICE_JOB_SOURCE, jid=req.job_id,
    )
    rows = [dict(r) for r in result]
    if not rows:
        raise HTTPException(status_code=404, detail=f"'{req.company_name}' 기업 또는 공고를 찾을 수 없습니다")

    all_skills = {r["skill"] for r in rows}
    missing = []
    for r in rows:
        if r["skill"] not in user_set:
            missing.append({
                "skill": r["skill"],
                "job_count": r["job_count"],
                "required": r["required"],
                "importance_score": round(r["importance"] or 0.0, 3),
            })
    if req.job_id:
        # 공고 하나면 공고 수가 모두 1 → 필수 먼저, 그다음 국내 공고에 많이 나오는 순 (로드맵 직군 경로와 같은 기준)
        from src.common.roadmap_gap import cached_gap_stats
        cnt = cached_gap_stats(neo4j, rels="REQUIRES|PREFERS").all_count
        missing.sort(key=lambda m: (not m["required"], -cnt.get(m["skill"], 0), m["skill"]))

    # 비동기 로드맵 생성
    from src.api.routers.roadmap import _build_roadmap, new_task
    task_id = new_task()

    gap_for_roadmap = [m["skill"] for m in missing[:20]]

    background_tasks.add_task(
        _build_roadmap,
        task_id,
        canonical,
        req.job_id,  # 공고 지정이면 LLM 학습 팁도 그 공고 기준 문맥
        gap_for_roadmap,
        None,
        None,
        # 위 missing 정렬과 같은 기준 (설명 '왜 이 순서인가'에 씀)
        "이 공고의 필수 스킬을 먼저, 그다음 국내 공고에 많이 나오는 순서" if req.job_id else "이 기업 공고에서 많이 요구되는 순서",
    )

    return {
        "company": req.company_name,
        "job_id": req.job_id,
        "user_skills": list(user_set),
        "company_skills": list(all_skills),
        "missing_skills": missing[:20],
        "coverage": round(len(user_set & all_skills) / max(len(all_skills), 1) * 100, 1),
        "roadmap_task_id": task_id,
    }
