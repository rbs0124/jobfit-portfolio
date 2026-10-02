"""
공고 매칭 라우터 (기능 1 · 2)
- POST /jobs/match   : 스킬 기반 공고 매칭 (GNN Explore + Jaccard Exploit)
- POST /jobs/gap     : Gap Analysis (missing skills + priority)
"""

import logging
import math
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.api.deps import (
    get_model_store,
    get_skill_normalizer as get_normalizer,  # L2: 공유 캐시
    ModelStore,
    neo4j_session,
)
from src.api.real_pool import get_real_pool_store, RealPoolStore
from src.common.categories import (
    ALLOWED_JOB_CATEGORIES,
    category_freq_property,
    validate_job_category,
)
from src.common.project_config import get_cold_start_min_skills

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/jobs", tags=["jobs"])


def _cosine_sim_matrix(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    q = query / (np.linalg.norm(query) + 1e-9)
    m = matrix / (np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-9)
    return (m @ q)


def _idf(total_jobs: int, doc_freq: int) -> float:
    """
    희소성 가중치(IDF). 많은 공고가 요구하는 흔한 스킬일수록 작아짐.
    Git/SQL 같은 보편 스킬이 Gap 우선순위를 독점하는 빈도×빈도 문제를 보정.
    스무딩으로 0/음수 방지.
    """
    if total_jobs <= 0:
        return 1.0
    return math.log((1 + total_jobs) / (1 + max(doc_freq, 0))) + 1.0


def _jaccard(set_a: set, set_b: set) -> float:
    if not set_a and not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def _gnn_serve(user_skills: list[str], store: ModelStore, top_k: int = 50) -> list[int]:
    """
    GNN-cached cosine retrieval.

    A1+A2+D1 정리:
      - 학습 시점: Phase 4에서 GraphSAGE forward로 skill·job 임베딩 사전 계산 (offline GNN)
      - 서빙 시점: 위 캐시 + 사용자 보유 스킬 임베딩 mean-pool + cosine (online vector search)
      - encode_user_via_gnn() 호출로 model.encode_user() 가 진짜 실행됨
        (encode_user 구현이 mean인 한 결과는 inline mean과 같지만, 의도 표현이 명확)

    "런타임 GraphSAGE message passing" 은 아니다. 정직한 라벨: offline GNN + online vector.
    """
    user_emb = store.encode_user_via_gnn(user_skills)
    if user_emb is None:
        return []
    sims = _cosine_sim_matrix(user_emb, store.job_embeddings)
    top_indices = np.argsort(-sims)[:top_k].tolist()
    return top_indices


def _cold_start_fallback(user_skills: list[str], neo4j, top_k: int = 10) -> list[dict]:
    """
    Cold-start 폴백 (스킬 < cold_start_min_skills 또는 학습 어휘 매칭 실패).

    A7 정정: 이전 docstring은 "GDS nodeSimilarity"라 적었으나 실제 구현은 GDS 미사용.
    REQUIRES 엣지에서 사용자 스킬과 겹치는 수(count(DISTINCT hit)) 기준 단순 overlap Cypher.
    """
    result = neo4j.run(
        """
        MATCH (j:Job)-[:REQUIRES|PREFERS]->(hit:Skill)
        WHERE hit.name IN $skills
        WITH j, count(DISTINCT hit) AS overlap
        ORDER BY overlap DESC, j.job_id
        LIMIT $k
        MATCH (j)-[:REQUIRES|PREFERS]->(sk:Skill)
        WITH j, collect(DISTINCT sk.name) AS job_skills
        RETURN j.job_id AS job_id, j.title AS title,
               j.category AS category, j.company AS company,
               job_skills
        """,
        skills=user_skills, k=top_k,
    )
    return [dict(r) for r in result]


def _enrich_job_match_fields(jobs: list[dict], user_set: set[str]) -> None:
    """jaccard·match_count·missing_skills를 각 공고 dict에 채움 (제자리 수정)."""
    for job in jobs:
        job_set = set(job.get("job_skills") or [])
        job["jaccard"] = _jaccard(user_set, job_set)
        job["match_count"] = len(user_set & job_set)
        job["missing_skills"] = list(job_set - user_set)


# ── 스키마 ───────────────────────────────────────────────────────────────────

class MatchRequest(BaseModel):
    skills: list[str]
    category: str | None = None
    top_k: int = 10


class GapRequest(BaseModel):
    skills: list[str]
    job_id: str


class MatchRealRequest(BaseModel):
    """실공고 풀(한국 데이터)에서 추천. 학습 도메인 밖이라 inductive 추론."""
    skills: list[str]
    top_k: int = 10
    source: str | None = None  # "wanted" | "saramin" | None(전체)


# ── 엔드포인트 ───────────────────────────────────────────────────────────────

@router.post("/match")
def match_jobs(
    req: MatchRequest,
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    """
    기능 1: 스킬 기반 공고 매칭

    [아키텍처 — 의도된 설계]
    Stage 1 (recall, GNN cached embedding):
        Phase 4 에서 GraphSAGE 로 사전 학습된 job/skill 임베딩을 사용.
        user_emb = encode_user_via_gnn(canonical) — 보유 스킬 임베딩의 mean-pool.
        runtime GraphSAGE forward 는 호출하지 않음 (industry standard: Pinterest/LinkedIn 등 offline GNN + online vector search).
    Stage 2 (precision, Jaccard rerank):
        Top-50 후보를 보유 스킬과 직접 overlap(Jaccard)으로 재정렬.
        2-stage candidate generation & ranking 표준 패턴.

    [학습/서빙 objective mismatch — A3-3, A3-4 한계]
      학습: BCE link prediction (REQUIRES edge).
      서빙: cosine retrieval + Jaccard.
      두 objective 가 정확히 정렬되는지는 학습 후 ablation 필요 (B2-4, B2-5).

    [동작 분기]
    - 스킬 ≥ cold_start_min_skills: GNN cosine Top-50 → Jaccard 재랭킹 Top-K
    - 그 외: Cold Start 폴백 (REQUIRES overlap count Cypher — GDS 미사용)
    """
    normalizer = get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)

    user_set = set(canonical)

    cold_min = get_cold_start_min_skills()
    if len(canonical) < cold_min or not store.ready:
        # Cold Start 폴백
        jobs = _cold_start_fallback(canonical, neo4j, req.top_k)
        _enrich_job_match_fields(jobs, user_set)
        jobs.sort(key=lambda x: x["jaccard"], reverse=True)
        return {"jobs": jobs, "mode": "cold_start", "matched_skills": canonical}

    # GNN Explore
    top50_indices = _gnn_serve(canonical, store, top_k=50)
    if not top50_indices:
        jobs = _cold_start_fallback(canonical, neo4j, req.top_k)
        _enrich_job_match_fields(jobs, user_set)
        jobs.sort(key=lambda x: x["jaccard"], reverse=True)
        return {"jobs": jobs, "mode": "cold_start", "matched_skills": canonical}

    # Top-50 Job 정보 조회
    idx_to_job_id = {v: k for k, v in store.node_id_map.get("job", {}).items()}
    top50_job_ids = [idx_to_job_id[i] for i in top50_indices if i in idx_to_job_id]

    result = neo4j.run(
        """
        MATCH (j:Job)-[:REQUIRES|PREFERS]->(s:Skill)
        WHERE j.job_id IN $job_ids
        WITH j, collect(DISTINCT s.name) AS job_skills
        RETURN j.job_id AS job_id, j.title AS title,
               j.category AS category, j.company AS company,
               j.salary_range AS salary_range, job_skills
        """,
        job_ids=top50_job_ids,
    )
    jobs_data = [dict(r) for r in result]

    # Jaccard 재랭킹 (Exploit)
    _enrich_job_match_fields(jobs_data, user_set)

    # v0.2: 동점은 GNN 순위 → job_id 로 결정 (평가의 retrieve_v4_gnn 과 같은 규칙. 기존엔 Cypher 반환 순서에 좌우)
    gnn_rank = {jid: r for r, jid in enumerate(top50_job_ids)}
    jobs_data.sort(key=lambda x: (-x["jaccard"], gnn_rank.get(x["job_id"], 10**9), x["job_id"]))

    category_note = None
    if req.category:
        cat = validate_job_category(req.category)
        filtered = [j for j in jobs_data if j.get("category") == cat]
        if filtered:
            jobs_data = filtered
        else:
            # E14: silent fallback 제거 — 필터 결과 없음을 명시적으로 응답
            category_note = f"카테고리 '{cat}' 결과 없음 — 전체 카테고리로 반환"
            logger.info(f"카테고리 필터 '{cat}': GNN Top-50에 해당 카테고리 없음 → 전체 반환")

    # C12: trained=False (mock 임베딩) 시 클라이언트에 명시
    trained_flag = (store.meta.trained if store.meta else None)
    return {
        "jobs": jobs_data[:req.top_k],
        "mode": "gnn",
        "matched_skills": canonical,
        "category_note": category_note,
        "trained": trained_flag,
        "warning": None if trained_flag else "임베딩이 mock(랜덤)입니다 — 추천 품질 보장 안 됨",
    }


@router.post("/match_real")
def match_real_jobs(
    req: MatchRealRequest,
    store: Annotated[ModelStore, Depends(get_model_store)],
    pool: Annotated[RealPoolStore, Depends(get_real_pool_store)],
):
    """
    하이브리드 추천: 학습된 skill embedding 공간에서 실공고 풀과 매칭.

    - 학습은 Kaggle로 했지만 추천 대상은 한국 실공고
    - 유저 임베딩 = 학습 skill embedding의 mean pooling
    - 공고 임베딩 = 부팅 시 동일 방식으로 미리 계산 (real_pool_store)
    - 인덱스 없이 즉석 cosine top-K → 새 공고도 재학습 없이 추천 가능
    """
    if not store.ready:
        raise HTTPException(status_code=503, detail="모델이 준비되지 않았습니다")
    if not pool.ready:
        raise HTTPException(
            status_code=503,
            detail="실공고 풀이 비어있습니다. data/real_pool/*.json 을 추가하세요.",
        )

    normalizer = get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)

    # A2-5 수정: inline mean → 단일 헬퍼 통일
    user_emb = store.encode_user_via_gnn(canonical)
    if user_emb is None:
        raise HTTPException(
            status_code=422,
            detail="입력 스킬이 학습 어휘와 매칭되지 않습니다",
        )

    results = pool.search(user_emb, top_k=req.top_k * 3)  # 후보 충분히 뽑고
    # source 필터
    if req.source:
        results = [(j, s) for j, s in results if j.source == req.source]
    results = results[: req.top_k]

    user_set = set(canonical)
    jobs_out = []
    for job, sim in results:
        job_set = set(job.canonical_skills)
        jobs_out.append({
            "job_id": job.job_id,
            "title": job.title,
            "company": job.company,
            "source": job.source,
            "url": job.url,
            "location": job.location,
            "salary_range": job.salary_range,
            "job_skills": job.canonical_skills,
            "similarity": round(sim, 4),
            "match_count": len(user_set & job_set),
            "missing_skills": list(job_set - user_set),
        })

    return {
        "jobs": jobs_out,
        "mode": "real_pool",
        "trained": (store.meta.trained if store.meta else False),
        "matched_skills": canonical,
        "pool_size": len(pool.jobs),
    }


@router.post("/gap")
def gap_analysis(
    req: GapRequest,
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    """
    기능 2: Gap Analysis
    missing = job_skills - user_skills
    priority = category_freq(cf) × idf(전역 희소성)  — TF-IDF 형태
    """
    normalizer = get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)
    user_set = set(canonical)

    # 전체 공고 수 (IDF 분모용)
    total_jobs = (neo4j.run("MATCH (j:Job) RETURN count(j) AS n").single() or {}).get("n", 0)

    # 공고 스킬 + 카테고리 + 스킬별 전역 요구 빈도(skill_df) 조회
    result = neo4j.run(
        """
        MATCH (j:Job {job_id: $job_id})-[:REQUIRES|PREFERS]->(s:Skill)
        OPTIONAL MATCH (s)<-[:REQUIRES|PREFERS]-(allj:Job)
        WITH j, s, count(DISTINCT allj) AS skill_df
        RETURN j.category AS category,
               s.name AS skill,
               s.importance_score AS importance,
               skill_df,
               s.cf_Backend AS cf_Backend,
               s.cf_Frontend AS cf_Frontend,
               s.cf_ML_AI AS cf_ML_AI,
               s.cf_DevOps AS cf_DevOps,
               s.cf_Data AS cf_Data,
               s.cf_Mobile AS cf_Mobile,
               s.cf_Security AS cf_Security
        """,
        job_id=req.job_id,
    )
    rows = [dict(r) for r in result]
    if not rows:
        raise HTTPException(status_code=404, detail="공고를 찾을 수 없습니다")

    category = rows[0]["category"]
    cat_key = (
        category_freq_property(category)
        if category in ALLOWED_JOB_CATEGORIES
        else f"cf_{str(category).replace('/', '_')}"
    )

    missing = []
    for r in rows:
        if r["skill"] in user_set:
            continue
        importance = r["importance"] or 0.0
        cat_freq = r.get(cat_key) or 0.0
        idf = _idf(total_jobs, r.get("skill_df") or 0)
        # TF-IDF 형태: 카테고리 내 빈도(cf) × 전역 희소성(idf).
        # 전역 빈도인 importance는 idf와 중복이라 곱에서 제외(빈도² 편향 방지).
        priority = cat_freq * idf
        missing.append({
            "skill": r["skill"],
            "importance_score": round(importance, 3),
            "category_freq": round(cat_freq, 3),
            "idf": round(idf, 3),
            "priority_score": round(priority, 4),
        })

    missing.sort(key=lambda x: x["priority_score"], reverse=True)

    return {
        "job_id": req.job_id,
        "category": category,
        "user_skills": list(user_set),
        "missing_skills": missing,
    }
