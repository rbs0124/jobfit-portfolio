"""
Ablation 베이스라인 4종
V1: 키워드 매칭 (TF-IDF 코사인)
V2: Jaccard 유사도
V3: 가중치 Jaccard (REQUIRES=1.0, PREFERS=0.5)
V4: GraphSAGE GNN (현재 시스템)
"""

import numpy as np
from neo4j import Session


# ── 공통 헬퍼 ────────────────────────────────────────────────────────────────

def _fetch_all_jobs(session: Session) -> list[dict]:
    """전체 공고 + 스킬 (REQUIRES/PREFERS 가중치 포함) 로드."""
    result = session.run(
        """
        MATCH (j:Job)-[r:REQUIRES]->(s:Skill)
        WITH j, collect({skill: s.name, weight: r.weight}) AS req_skills
        OPTIONAL MATCH (j)-[p:PREFERS]->(ps:Skill)
        WITH j, req_skills, collect({skill: ps.name, weight: p.weight}) AS pref_skills
        RETURN j.job_id AS job_id, j.title AS title, j.category AS category,
               req_skills, pref_skills
        """
    )
    jobs = []
    for r in result:
        row = dict(r)
        # 스킬셋: {skill: weight}
        skills_w = {}
        for s in (row["req_skills"] or []):
            if s["skill"]:
                skills_w[s["skill"]] = float(s["weight"] or 1.0)
        for s in (row["pref_skills"] or []):
            if s["skill"]:
                skills_w[s["skill"]] = float(s["weight"] or 0.5)
        row["skills_weighted"] = skills_w
        row["skills_set"] = set(skills_w.keys())
        jobs.append(row)
    return jobs


# ── V1: 키워드 매칭 (TF-IDF 코사인) ─────────────────────────────────────────

def retrieve_v1_keyword(user_skills: list[str], jobs: list[dict], top_k: int = 10) -> list[str]:
    """V1: 스킬 키워드 출현 빈도 기반 코사인 유사도."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    user_doc = " ".join(user_skills)
    job_docs = [" ".join(j["skills_set"]) for j in jobs]
    all_docs = [user_doc] + job_docs

    vec = TfidfVectorizer()
    tfidf = vec.fit_transform(all_docs)

    user_vec = tfidf[0]
    job_vecs = tfidf[1:]

    sims = (job_vecs @ user_vec.T).toarray().flatten()
    top_indices = np.argsort(-sims)[:top_k]
    return [jobs[i]["job_id"] for i in top_indices]


# ── V2: Jaccard 유사도 ────────────────────────────────────────────────────────

def retrieve_v2_jaccard(user_skills: list[str], jobs: list[dict], top_k: int = 10) -> list[str]:
    """V2: 단순 Jaccard (가중치 없음)."""
    user_set = set(user_skills)
    scored = []
    for j in jobs:
        inter = len(user_set & j["skills_set"])
        union = len(user_set | j["skills_set"])
        score = inter / union if union > 0 else 0.0
        scored.append((j["job_id"], score))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [jid for jid, _ in scored[:top_k]]


# ── V3: 가중치 Jaccard ────────────────────────────────────────────────────────

def retrieve_v3_weighted_jaccard(user_skills: list[str], jobs: list[dict], top_k: int = 10) -> list[str]:
    """
    V3: REQUIRES(1.0) / PREFERS(0.5) 가중치 적용 Jaccard.

    경고 (C8): 현재 데이터셋(Kaggle)에는 REQUIRES/PREFERS 구분 정보가 없어
    Phase 2에서 모든 엣지를 REQUIRES(weight=1.0)로 적재한다.
    이 경우 모든 weight=1.0이 되어 V3 결과는 V2(Jaccard)와 산술적으로 동일하다.
    PREFERS 구분이 있는 데이터셋(원티드 우대사항 등)에서만 의미 있는 baseline.
    평가 보고 시 V3 결과는 별도 표기 또는 V2와 합쳐 표시 권장.
    """
    user_set = set(user_skills)
    scored = []
    for j in jobs:
        sw = j["skills_weighted"]
        intersection_w = sum(sw.get(s, 0.0) for s in user_set if s in sw)
        union_w = sum(sw.values()) + len(user_set - set(sw.keys()))
        score = intersection_w / union_w if union_w > 0 else 0.0
        scored.append((j["job_id"], score))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [jid for jid, _ in scored[:top_k]]


# ── V4: GraphSAGE GNN ────────────────────────────────────────────────────────

def retrieve_v4_gnn(
    user_skills: list[str], store, jobs: list[dict], top_k: int = 10,
    use_eval_embedding: bool = True,
) -> list[str]:
    """
    V4: 사전 학습된 GNN 임베딩(caching) + 사용자 임베딩 mean-pool + cosine → Top-50 → Jaccard 재랭킹.

    A1-2 wiring: use_eval_embedding=True (default) 시 train-only embedding 사용 (C4 누수 차단).
    파일 없으면 서빙용으로 fallback + 경고.

    [학습 후 검증 필요 — B2-5, B2-6, B2-7]
    본 함수가 측정하는 것은 "학습된 GNN 임베딩이 후보 회수에 의미 있는 gain 을 주는가" 일 뿐:
      - 최종 rank 는 Jaccard 가 결정 → GNN ablation 효과는 Top-50 후보 품질에 한정
      - V4 vs V2 격차가 작으면 (B2-5) GNN caching 효과 작음 → 학습 가치 의문
      - V4 (eval embedding) vs V4 (full embedding) 차이가 작으면 (B2-7) C4 누수 영향 작음
    위 모두 Phase 1~4 학습 + Phase 7 평가 결과 없이는 결론 불가.

    [A7-2 indirect alignment 가설]
    "BCE link prediction loss 가 cosine alignment 를 학습한다" 는 가설.
    실 학습 후 (job_emb, skill_emb) cosine 분포 ablation 으로 확인 필요 (B2-4).
    """
    if not store.ready:
        return retrieve_v3_weighted_jaccard(user_skills, jobs, top_k)

    skill_to_idx = store.node_id_map.get("skill", {})
    idxs = [skill_to_idx[s] for s in user_skills if s in skill_to_idx]
    if not idxs:
        return retrieve_v3_weighted_jaccard(user_skills, jobs, top_k)

    # A1-2: 평가 시 train-only embedding 우선 사용
    if use_eval_embedding and store.skill_embeddings_eval is not None:
        skill_arr = store.skill_embeddings_eval
        job_arr   = store.job_embeddings_eval
    else:
        skill_arr = store.skill_embeddings
        job_arr   = store.job_embeddings
        if use_eval_embedding:
            import logging
            logging.getLogger(__name__).warning(
                "V4 평가: train-only embedding 없음 → 서빙용 embedding 사용 (C4 누수 발생)"
            )

    skill_embs = skill_arr[idxs]
    user_emb = skill_embs.mean(axis=0)
    u = user_emb / (np.linalg.norm(user_emb) + 1e-9)
    m = job_arr / (np.linalg.norm(job_arr, axis=1, keepdims=True) + 1e-9)
    sims = m @ u

    idx_to_job_id = {v: k for k, v in store.node_id_map.get("job", {}).items()}
    top50 = np.argsort(-sims)[:50]
    top50_ids = {idx_to_job_id[i] for i in top50 if i in idx_to_job_id}

    # Jaccard 재랭킹
    user_set = set(user_skills)
    candidate_jobs = [j for j in jobs if j["job_id"] in top50_ids]
    scored = []
    for j in candidate_jobs:
        inter = len(user_set & j["skills_set"])
        union = len(user_set | j["skills_set"])
        score = inter / union if union > 0 else 0.0
        scored.append((j["job_id"], score))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [jid for jid, _ in scored[:top_k]]
