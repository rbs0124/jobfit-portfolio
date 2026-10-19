"""
Ablation 베이스라인
V1: 키워드 매칭 (스킬 단위 TF-IDF 코사인)
V2: Jaccard 유사도
V3: 가중치 Jaccard (REQUIRES=1.0, PREFERS=0.5)
V4: GraphSAGE GNN job 임베딩 후보(Top-50) → Jaccard 재정렬 (2026-10-07 이전 서빙 방식 — 비교용으로 유지)
V4_pure: GraphSAGE GNN job 임베딩 cosine 순위만 사용 (재정렬 없음 — GNN 자체 성능 측정용)
V4_skillmean: 공고 = 그 공고 스킬 임베딩(GNN 학습)의 mean-pool, cosine 순위만 (2026-10-07)
V4_skillmean_rr: V4_skillmean 후보(Top-50) → Jaccard 재정렬 (2026-10-07 이후 서빙 방식, src/api/routers/jobs.py)

v0.2 변경점
  - _fetch_all_jobs: ORDER BY j.job_id → 공고 순서 결정적 (실행마다 결과가 바뀌던 원인 1)
  - 모든 랭킹: 동점 시 job_id 오름차순으로 2차 정렬 (원인 2: 템플릿 복제로 동점 수천 개)
  - V1: 스킬 이름 하나 = 토큰 하나 (기본 토크나이저가 C, C++, C#, R 을 버리고 Node.js 를 쪼개던 문제)
  - V4: 후보 Top-50 을 '전달된 jobs(평가 풀)' 안에서만 선택 (풀 밖 공고로 후보가 채워져 0점 나는 문제 차단)
  - V4: 모델 미로딩 시 조용히 V3 로 대체되던 동작 제거 (allow_fallback=False 기본)
  - PREFERS 와 REQUIRES 가 같은 스킬에 동시에 있으면 큰 가중치(REQUIRES) 유지
"""

from __future__ import annotations

import logging
import os

import numpy as np
from neo4j import Session

from src.common.skill_vectors import skill_mean, unit_rows

logger = logging.getLogger(__name__)

_SKILLSET_REQUIRES_ONLY = os.getenv("JOBFIT_EVAL_SKILLSET", "all").lower() == "requires"

# ── 공통 헬퍼 ────────────────────────────────────────────────────────────────

def _fetch_all_jobs(session: Session) -> list[dict]:
    """전체 공고 + 스킬 (REQUIRES/PREFERS 가중치 포함) 로드. job_id 오름차순."""
    result = session.run(
        """
        MATCH (j:Job)-[r:REQUIRES|PREFERS]->(s:Skill)
        WITH j, collect({skill: s.name, weight: r.weight, rel: type(r)}) AS edges
        RETURN j.job_id AS job_id, j.title AS title, j.category AS category,
               coalesce(j.source, 'kaggle') AS source, edges
        ORDER BY j.job_id
        """
    )
    jobs = []
    for r in result:
        row = dict(r)
        skills_w: dict[str, float] = {}
        for e in (row.pop("edges") or []):
            name = e.get("skill")
            if not name:
                continue
            default_w = 1.0 if e.get("rel") == "REQUIRES" else 0.5
            w = float(e["weight"]) if e.get("weight") is not None else default_w
            skills_w[name] = max(w, skills_w.get(name, 0.0))
        row["skills_weighted"] = skills_w
        # JOBFIT_EVAL_SKILLSET=requires: 정답 판정 · V1/V2/V4 는 REQUIRES 만, PREFERS 는 V3 가중치에만 반영
        # (scripts/derive_preferred_skills.py 의 추정 우대 스킬이 정답을 바꾸지 않게 V3 효과만 격리할 때). 기본 'all' = 기존 동작.
        if _SKILLSET_REQUIRES_ONLY:
            row["skills_set"] = {e["skill"] for e in (r["edges"] or []) if e.get("skill") and e.get("rel") == "REQUIRES"}
        else:
            row["skills_set"] = set(skills_w.keys())
        jobs.append(row)
    return jobs


def _rank(scored: list[tuple[str, float]], top_k: int) -> list[str]:
    """점수 내림차순, 동점은 job_id 오름차순 (결정적)."""
    scored.sort(key=lambda x: (-x[1], x[0]))
    return [jid for jid, _ in scored[:top_k]]


# ── V1: 키워드 매칭 (TF-IDF 코사인) ─────────────────────────────────────────

def retrieve_v1_keyword(user_skills: list[str], jobs: list[dict], top_k: int = 10) -> list[str]:
    """V1: 스킬 단위 TF-IDF 코사인 유사도."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    if not jobs:
        return []
    docs = [sorted(set(user_skills))] + [sorted(j["skills_set"]) for j in jobs]
    vec = TfidfVectorizer(analyzer=lambda doc: doc, lowercase=False)
    tfidf = vec.fit_transform(docs)
    sims = (tfidf[1:] @ tfidf[0].T).toarray().ravel()
    scored = [(jobs[i]["job_id"], float(sims[i])) for i in range(len(jobs))]
    return _rank(scored, top_k)


# ── V2: Jaccard 유사도 ────────────────────────────────────────────────────────

def _jaccard(a: set, b: set) -> float:
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def retrieve_v2_jaccard(user_skills: list[str], jobs: list[dict], top_k: int = 10) -> list[str]:
    """V2: 단순 Jaccard (가중치 없음)."""
    user_set = set(user_skills)
    return _rank([(j["job_id"], _jaccard(user_set, j["skills_set"])) for j in jobs], top_k)


# ── V3: 가중치 Jaccard ────────────────────────────────────────────────────────

def retrieve_v3_weighted_jaccard(user_skills: list[str], jobs: list[dict], top_k: int = 10) -> list[str]:
    """
    V3: REQUIRES(1.0) / PREFERS(0.5) 가중치 적용 Jaccard.
    PREFERS 데이터가 없으면 모든 weight=1.0 → V2 와 산술적으로 동일 (C8).
    """
    user_set = set(user_skills)
    scored = []
    for j in jobs:
        sw = j["skills_weighted"]
        intersection_w = sum(sw[s] for s in user_set if s in sw)
        union_w = sum(sw.values()) + len(user_set - sw.keys())
        scored.append((j["job_id"], intersection_w / union_w if union_w > 0 else 0.0))
    return _rank(scored, top_k)


# ── V4: GraphSAGE GNN ────────────────────────────────────────────────────────

def _gnn_arrays(store, use_eval_embedding: bool):
    if use_eval_embedding and store.skill_embeddings_eval is not None:
        return store.skill_embeddings_eval, store.job_embeddings_eval
    if use_eval_embedding:
        logger.warning("V4 평가: train-only embedding 없음 → 서빙용 embedding 사용 (C4 누수 발생)")
    return store.skill_embeddings, store.job_embeddings


def _gnn_scores(user_skills: list[str], store, jobs: list[dict], use_eval_embedding: bool):
    """jobs 각각에 대한 GNN cosine 점수. 매핑 안 되는 공고는 제외. 반환: [(job_id, score)]"""
    skill_to_idx = store.node_id_map.get("skill", {})
    idxs = [skill_to_idx[s] for s in user_skills if s in skill_to_idx]
    if not idxs:
        return []
    skill_arr, job_arr = _gnn_arrays(store, use_eval_embedding)
    u = skill_arr[idxs].mean(axis=0)
    u = u / (np.linalg.norm(u) + 1e-9)
    job_map = store.node_id_map.get("job", {})
    pairs = [(j["job_id"], job_map[j["job_id"]]) for j in jobs if j["job_id"] in job_map]
    if not pairs:
        return []
    rows = np.fromiter((p[1] for p in pairs), dtype=np.int64, count=len(pairs))
    m = job_arr[rows]
    m = m / (np.linalg.norm(m, axis=1, keepdims=True) + 1e-9)
    sims = m @ u
    return [(pairs[i][0], float(sims[i])) for i in range(len(pairs))]


def _require_ready(store, allow_fallback: bool) -> bool:
    if store.ready:
        return True
    if not allow_fallback:
        raise RuntimeError("V4 평가: GNN 모델 미로딩 — V4 가 V3 로 조용히 대체되는 것을 차단 (allow_fallback=False)")
    logger.warning("V4: GNN 미로딩 → V3 로 대체 (allow_fallback=True)")
    return False


def retrieve_v4_gnn(
    user_skills: list[str], store, jobs: list[dict], top_k: int = 10,
    use_eval_embedding: bool = True, allow_fallback: bool = False, n_candidates: int = 50,
) -> list[str]:
    """V4: GNN cosine Top-50 (jobs 안에서만) → Jaccard 재정렬. 2026-10-07 이전 서빙(match_jobs) 방식 — 비교용."""
    if not _require_ready(store, allow_fallback):
        return retrieve_v3_weighted_jaccard(user_skills, jobs, top_k)
    scored = _gnn_scores(user_skills, store, jobs, use_eval_embedding)
    if not scored:
        return []
    cand_ids = set(_rank(scored, n_candidates))
    user_set = set(user_skills)
    rerank = [(j["job_id"], _jaccard(user_set, j["skills_set"])) for j in jobs if j["job_id"] in cand_ids]
    return _rank(rerank, top_k)


def retrieve_v4_pure(
    user_skills: list[str], store, jobs: list[dict], top_k: int = 10,
    use_eval_embedding: bool = True, allow_fallback: bool = False,
) -> list[str]:
    """V4_pure: GNN cosine 순위만 (Jaccard 재정렬 없음)."""
    if not _require_ready(store, allow_fallback):
        return retrieve_v3_weighted_jaccard(user_skills, jobs, top_k)
    return _rank(_gnn_scores(user_skills, store, jobs, use_eval_embedding), top_k)


# ── V4_skillmean: 공고 = 공고 스킬 임베딩 mean-pool (2026-10-07) ─────────────────

_UNIT_CACHE: dict[int, np.ndarray] = {}
_JOB_VEC_CACHE: dict[tuple[int, str], np.ndarray] = {}   # (id(스킬 배열), job_id) → 공고 벡터


def _skillmean_scores(user_skills: list[str], store, jobs: list[dict], use_eval_embedding: bool):
    """jobs 각각에 대한 cos(사용자 스킬 mean, 공고 스킬 mean). 스킬 임베딩은 V4 와 같은 배열(평가용 train-only).
    공고 쪽은 그 공고의 skills_set 만 쓰므로 V2 와 같은 정보량. 매핑 스킬 없는 공고는 0 벡터(점수 0)."""
    skill_arr, _ = _gnn_arrays(store, use_eval_embedding)
    key = id(skill_arr)
    unit = _UNIT_CACHE.get(key)
    if unit is None:
        unit = _UNIT_CACHE[key] = unit_rows(skill_arr)
    s2i = store.node_id_map.get("skill", {})
    u = skill_mean(unit, s2i, user_skills)
    if u is None:
        return []
    zero = np.zeros(unit.shape[1], dtype=unit.dtype)
    vecs = []
    for j in jobs:
        v = _JOB_VEC_CACHE.get((key, j["job_id"]))
        if v is None:
            v = skill_mean(unit, s2i, j["skills_set"])
            v = _JOB_VEC_CACHE[(key, j["job_id"])] = zero if v is None else v
        vecs.append(v)
    sims = np.stack(vecs) @ u if vecs else np.empty(0)
    return [(j["job_id"], float(x)) for j, x in zip(jobs, sims)]


def retrieve_v4_skillmean(
    user_skills: list[str], store, jobs: list[dict], top_k: int = 10,
    use_eval_embedding: bool = True, allow_fallback: bool = False,
) -> list[str]:
    """V4_skillmean: 공고 스킬 mean-pool cosine 순위만 (재정렬 없음)."""
    if not _require_ready(store, allow_fallback):
        return retrieve_v3_weighted_jaccard(user_skills, jobs, top_k)
    return _rank(_skillmean_scores(user_skills, store, jobs, use_eval_embedding), top_k)


def retrieve_v4_skillmean_rr(
    user_skills: list[str], store, jobs: list[dict], top_k: int = 10,
    use_eval_embedding: bool = True, allow_fallback: bool = False, n_candidates: int = 50,
) -> list[str]:
    """V4_skillmean_rr: 공고 스킬 mean-pool cosine Top-50 → Jaccard 재정렬. 2026-10-07 이후 서빙(match_jobs) 방식."""
    if not _require_ready(store, allow_fallback):
        return retrieve_v3_weighted_jaccard(user_skills, jobs, top_k)
    cand_ids = set(_rank(_skillmean_scores(user_skills, store, jobs, use_eval_embedding), n_candidates))
    user_set = set(user_skills)
    return _rank([(j["job_id"], _jaccard(user_set, j["skills_set"])) for j in jobs if j["job_id"] in cand_ids], top_k)
