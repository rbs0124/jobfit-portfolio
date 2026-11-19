"""
공고 매칭 라우터 (기능 1 · 2)
- POST /jobs/match   : 스킬 기반 공고 매칭 (GNN·SBERT 혼합 Explore + 직무 방향성 Exploit)
- POST /jobs/gap     : Gap Analysis (missing skills + priority)
"""

import logging
import math
from collections import Counter
from typing import Annotated, Callable

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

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
from src.common.skill_vectors import skill_mean, unit_rows

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/jobs", tags=["jobs"])

# 2026-11-07: /jobs/match 노출 후보는 직접 수집한 국내 공고만 (평가 후보 base 1,913건과 같은 집합).
# 해외 v3 공고는 스킬 임베딩 학습 그래프에만 쓰이고 추천 결과에는 나오지 않는다.
SERVICE_JOB_SOURCE = "wanted"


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


def _hyb_unit(store: ModelStore) -> np.ndarray:
    """2026-10-22: 스킬 벡터 = [0.5·unit(SBERT) ; 0.5·unit(GNN)] (HYB). 평가 S2 HYB_sm 과 같은 정의
    (paper/KR_SETS_RESULTS_20261022.md). SBERT 는 정규화기가 읽은 processed_dir/skill_embeddings.npy —
    행 순서가 GNN 노드 순서와 다르면 GNN 만 쓴다."""
    gnn = store.skill_embeddings
    cached = _HYB_CACHE.get(id(gnn))
    if cached is not None:
        return cached
    norm = get_normalizer()
    sbert = norm.canonical_embeddings
    s2i = store.node_id_map.get("skill", {})
    if sbert is None or sbert.shape[0] != gnn.shape[0] or any(
        s2i.get(name) != i for i, name in enumerate(norm.canonical_skills)
    ):
        logger.warning("SBERT 스킬 임베딩이 GNN 노드 순서와 다름 — HYB 대신 GNN 스킬 임베딩만 사용")
        unit = unit_rows(gnn)
    else:
        unit = unit_rows(np.hstack([0.5 * unit_rows(sbert), 0.5 * unit_rows(gnn)]))
    _HYB_CACHE.clear()   # 모델 재로딩 시 이전 배열 캐시 버림
    _HYB_CACHE[id(gnn)] = unit
    return unit


_HYB_CACHE: dict[int, np.ndarray] = {}


def _job_skill_index(store: ModelStore, neo4j) -> tuple[list[str], np.ndarray, np.ndarray, Callable[[str], float]]:
    """그래프 전체 공고의 '스킬 임베딩 mean-pool' 행렬 (첫 요청 때 1회 계산 후 store 에 캐시).
    서빙용 skill_embeddings 사용 (평가는 train-only — C4).
    2026-10-22: 공고 스킬은 REQUIRES 만 (평가와 같음 — 우대 스킬은 정답·검색 집합에서 제외), 스킬 벡터는 HYB.
    [한계] 서버 기동 후 그래프에 추가된 공고는 재시작 전까지 후보에 없음 (기존 job_embeddings 캐시와 같은 성질)."""
    if store.job_skill_index is None:
        unit = _hyb_unit(store)
        s2i = store.node_id_map.get("skill", {})
        rows = neo4j.run(
            "MATCH (j:Job {source: $src})-[:REQUIRES]->(s:Skill) "
            "RETURN j.job_id AS job_id, j.category AS category, collect(DISTINCT s.name) AS skills ORDER BY job_id",
            src=SERVICE_JOB_SOURCE,
        )
        ids, vecs, cats, df = [], [], [], Counter()
        for r in rows:
            df.update(r["skills"])
            v = skill_mean(unit, s2i, r["skills"])
            if v is not None:
                ids.append(r["job_id"])
                vecs.append(v)
                cats.append(r["category"] or "")
        # 2026-11-19: 질의 희소성 가중용 IDF (N = 국내 공고 전체, df = REQUIRES 기준 — 평가 eval_rank_tweaks.py 와 같은 정의)
        n_all = neo4j.run("MATCH (j:Job {source: $src}) RETURN count(j) AS n", src=SERVICE_JOB_SOURCE).single()["n"]
        store.job_skill_index = (
            ids,
            np.stack(vecs) if vecs else np.empty((0, unit.shape[1])),
            np.array(cats, dtype=object),
            lambda s: _idf(n_all, df.get(s, 0)),
        )
        logger.info(f"공고 스킬 mean-pool 인덱스 생성: {len(ids)}건")
    return store.job_skill_index


def _skillmean_candidates(
    user_skills: list[str], store: ModelStore, neo4j, top_k: int = 50, category: str | None = None
) -> list[tuple[str, float]]:
    """
    Stage 1 후보 생성 — 2026-10-07 C1 변경.

    사용자 = 보유 스킬 임베딩 mean-pool, 공고 = 그 공고 스킬 임베딩 mean-pool → cosine Top-K (job_id 순).
    스킬 임베딩은 Phase 4 GraphSAGE 학습 결과(offline GNN). 기존 '공고 = GNN job 임베딩' 방식은 질의와 공고가
    다른 공간에 있어(자기 검색 순위 중앙값 수백 위) 후보 품질이 낮았음 → 평가 V4 .062 → V4_skillmean_rr .162
    (P@10, dedup·Jac≥0.3, seed 3개 평균. results/COMPARISON_kaggle_vs_merged_20261006.md 9절).
    real_pool(실공고) 매칭과 같은 방식. "런타임 GraphSAGE message passing" 아님 — offline GNN 스킬 임베딩 + online vector.
    """
    s2i = store.node_id_map.get("skill", {})
    ids, mat, cats, idf_of = _job_skill_index(store, neo4j)
    # 2026-11-19: 질의 = 희소성(IDF) 가중 평균 (Python·Linux 같은 흔한 스킬이 방향을 지배하지 않게).
    # 사후 탐색 비교 B 채택 — Wrong@10 .166→.156, 3/3 seed 유의 (paper/KR_SETS_EVAL_PREREG_20261022.md 9절, results/kr_sets_tweaks/)
    u = skill_mean(_hyb_unit(store), s2i, user_skills, weights={s: idf_of(s) for s in user_skills})
    if u is None:
        return []
    if not ids:
        return []
    sims = mat @ u
    # 2026-11-07: 직군을 고르면 Top-K 를 뽑기 '전에' 그 직군 공고로 좁힘
    # (이전: 전체 Top-50 뒤에 거르기 → 내 스킬과 먼 직군은 결과가 0~3개)
    pool = range(len(ids)) if not category else np.flatnonzero(cats == category).tolist()
    # 동점은 job_id 오름차순 (평가 _rank 와 같은 규칙)
    order = sorted(pool, key=lambda i: (-sims[i], ids[i]))[:top_k]
    return [(ids[i], float(sims[i])) for i in order]


def _minmax(x: np.ndarray) -> np.ndarray:
    lo, hi = float(x.min()), float(x.max())
    return (x - lo) / (hi - lo) if hi > lo else np.zeros_like(x)


def _role_direction_rerank(user_skills: list[str], cands: list[tuple[str, float]], neo4j,
                           weights: dict[str, float] | None = None) -> dict[str, tuple[float, float]]:
    """
    2026-10-22 RD(직무 방향성) 재정렬 — 평가 S2 HYB_sm+RD 와 같은 식 (scripts/eval_kr_sets.py with_rd).
      p(r|q) = mean_{s∈q} share(r, s)   ← Neo4j (Role)-[:NEEDS {relation:'used'}]->(Skill), 국내 base 공고로 집계
      2026-11-19: weights 가 있으면 가중 평균 Σ w_s·share / Σ w_s (IDF, scripts/eval_rank_tweaks.py 안 B)
      공고 적합도 = max_{r ∈ 공고 직무} p(r|q)   (직무 라벨 없는 공고 = 0)
      최종 = 0.5·minmax(cosine) + 0.5·minmax(적합도)   (후보 50개 안에서)
    반환: job_id → (최종 점수, 적합도)
    2026-11-07부터 후보는 국내 공고(SERVICE_JOB_SOURCE)뿐이며, base 1,913건 중 3건만 직무 라벨이 없다(적합도 0).
    """
    ids = [j for j, _ in cands]
    w = {s: (weights or {}).get(s, 1.0) for s in user_skills}
    rows = neo4j.run(
        """
        MATCH (r:Role)-[e:NEEDS {relation: 'used'}]->(s:Skill) WHERE s.name IN $skills
        WITH r, sum(e.share * $w[s.name]) / $tw AS p
        MATCH (j:Job)-[:HAS_ROLE]->(r) WHERE j.job_id IN $ids
        RETURN j.job_id AS job_id, max(p) AS fit
        """,
        skills=user_skills, w=w, tw=float(sum(w.values())), ids=ids,
    )
    fit_of = {r["job_id"]: float(r["fit"]) for r in rows}
    fit = np.array([fit_of.get(j, 0.0) for j in ids])
    final = 0.5 * _minmax(np.array([s for _, s in cands])) + 0.5 * _minmax(fit)
    return {j: (float(f), float(a)) for j, f, a in zip(ids, final, fit)}


def _cold_start_fallback(user_skills: list[str], neo4j, top_k: int = 10, category: str | None = None) -> list[dict]:
    """
    Cold-start 폴백 (스킬 < cold_start_min_skills 또는 학습 어휘 매칭 실패).

    A7 정정: 이전 docstring은 "GDS nodeSimilarity"라 적었으나 실제 구현은 GDS 미사용.
    REQUIRES 엣지에서 사용자 스킬과 겹치는 수(count(DISTINCT hit)) 기준 단순 overlap Cypher.
    2026-11-19: 자르기 전에 '겹치는 수 많은 순 → 공고 스킬 수 적은 순(= Jaccard 높은 순)'으로 정렬.
    (이전: 겹치는 수 → job_id 순으로 자른 뒤 Jaccard 정렬 → 스킬 1개면 수백 건 중 번호 작은 10건이 나왔음)
    """
    result = neo4j.run(
        """
        MATCH (j:Job {source: $src})-[:REQUIRES|PREFERS]->(hit:Skill)
        WHERE hit.name IN $skills AND ($cat IS NULL OR j.category = $cat)
        WITH j, count(DISTINCT hit) AS overlap
        MATCH (j)-[:REQUIRES|PREFERS]->(sk:Skill)
        WITH j, overlap, collect(DISTINCT sk.name) AS job_skills
        ORDER BY overlap DESC, size(job_skills), j.job_id
        LIMIT $k
        RETURN j.job_id AS job_id, j.title AS title,
               j.category AS category, j.company AS company,
               job_skills
        """,
        skills=user_skills, k=top_k, src=SERVICE_JOB_SOURCE, cat=category,
    )
    return [dict(r) for r in result]


def job_url(job_id: str | None) -> str | None:
    """국내 수집 공고의 원본 공고 페이지 주소. job_id 'wanted:<번호>' → .../wd/<번호>.

    수집 데이터(data/sets/{base,test}/jobs.csv)의 url 열과 같은 규칙 (2,974건 전부 일치 확인, 2026-11-10).
    국내 공고가 아니면 None. 오래된 공고는 마감되어 있을 수 있다.
    """
    src, _, num = (job_id or "").partition(":")
    return f"https://www.wanted.co.kr/wd/{num}" if src == SERVICE_JOB_SOURCE and num.isdigit() else None


FEW_SKILLS = 3   # 2026-11-19: 인식된 스킬이 이보다 적으면 안내 (1~2개는 비슷한 점수 공고가 수백 건이라 순위가 불안정)


def _skill_note(n_skills: int, cat: str | None) -> str | None:
    """인식된 스킬 수가 적을 때 직군 선택·스킬 추가를 권하는 안내. 순위는 바꾸지 않는다."""
    if n_skills == 0:
        return "입력한 스킬을 하나도 인식하지 못했습니다. 기술 이름(예: Python, React)을 입력해 보세요."
    if n_skills >= FEW_SKILLS:
        return None
    if cat:
        return f"인식된 스킬이 {n_skills}개뿐이라 순위가 정확하지 않을 수 있습니다. 스킬을 {FEW_SKILLS}개 이상 입력해 보세요."
    return (f"인식된 스킬이 {n_skills}개뿐이라 맞는 공고를 고르기 어렵습니다. "
            f"원하는 직군을 고르거나 스킬을 {FEW_SKILLS}개 이상 입력해 보세요.")


def _dedup_reposts(jobs: list[dict]) -> list[dict]:
    """같은 회사·같은 제목(다시 올린 공고, 국내 8묶음 16건)은 순위가 높은 1건만. 순서 유지."""
    seen: set[tuple] = set()
    out = []
    for j in jobs:
        key = (j.get("company"), j.get("title"))
        if key not in seen:
            seen.add(key)
            out.append(j)
    return out


def _enrich_job_match_fields(jobs: list[dict], user_set: set[str]) -> None:
    """jaccard·match_count·missing_skills를 각 공고 dict에 채움 (제자리 수정)."""
    for job in jobs:
        job_set = set(job.get("job_skills") or [])
        job["jaccard"] = _jaccard(user_set, job_set)
        job["url"] = job_url(job.get("job_id"))
        job["match_count"] = len(user_set & job_set)
        job["missing_skills"] = list(job_set - user_set)


# ── 스키마 ───────────────────────────────────────────────────────────────────

class MatchRequest(BaseModel):
    skills: list[str]
    category: str | None = None
    top_k: int = Field(10, ge=1, le=50)   # 2026-11-19: 후보가 50개라 그 이상은 의미 없음 (-1 → 49개 나오던 문제)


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
    Stage 1 (recall, GNN cached skill embedding — 2026-10-07 C1 변경):
        Phase 4 에서 GraphSAGE 로 사전 학습된 skill 임베딩을 사용.
        사용자 = 보유 스킬 임베딩 mean-pool, 공고 = 그 공고 스킬 임베딩 mean-pool → cosine Top-50 (_skillmean_candidates).
        (변경 전: 공고 = GNN job 임베딩. 질의와 공간이 어긋나 후보 품질이 낮았음 — 평가 V4 vs V4_skillmean_rr)
        runtime GraphSAGE forward 는 호출하지 않음 (offline GNN + online vector search).
        2026-10-22: 스킬 벡터 = SBERT·GNN 혼합(HYB), 국내 base + v3 합친 그래프(G_v3+W)로 학습한 S2 모델.
    Stage 2 (precision, 직무 방향성 RD 재정렬 — 2026-10-22, 이전: Jaccard):
        Top-50 후보를 0.5·cosine + 0.5·직무 적합도(Neo4j Role-NEEDS)로 재정렬 (_role_direction_rerank).
        근거: 국내 test 836건, 상위 10개 중 직무가 완전히 다른 공고 .260(이전 서비스) → .166
        (paper/KR_SETS_RESULTS_20261022.md H4, seed 3/3 유의). 응답의 jaccard 는 표시용으로만 남김.

    [학습/서빙 objective mismatch — A3-3, A3-4 한계]
      학습: BCE link prediction (REQUIRES edge).
      서빙: cosine retrieval + 직무 방향성(RD) 재정렬.
      두 objective 가 정확히 정렬되는지는 학습 후 ablation 필요 (B2-4, B2-5).

    [동작 분기]
    - 스킬 ≥ cold_start_min_skills: 스킬 mean-pool cosine Top-50 → RD 재랭킹 Top-K
    - 그 외: Cold Start 폴백 (REQUIRES overlap count Cypher — GDS 미사용)
    """
    normalizer = get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)

    user_set = set(canonical)
    cat = validate_job_category(req.category) if req.category else None
    # 2026-11-07: 직군 필터 결과가 비면 전체로 바꾸지 않고 빈 결과 + 안내 (이전 E14 방식은 화면에서 안내가 안 보여 직군이 무시된 것처럼 보였음)
    empty_note = f"'{cat}' 직군 공고 중 입력한 스킬과 겹치는 공고가 없습니다." if cat else None

    def cold_start_response():
        jobs = _cold_start_fallback(canonical, neo4j, req.top_k + 5, cat)   # 중복 제거 여유분
        _enrich_job_match_fields(jobs, user_set)
        jobs.sort(key=lambda x: x["jaccard"], reverse=True)
        jobs = _dedup_reposts(jobs)[:req.top_k]
        return {"jobs": jobs, "mode": "cold_start", "matched_skills": canonical,
                "category_note": None if jobs else empty_note,
                "skill_note": _skill_note(len(canonical), cat)}

    cold_min = get_cold_start_min_skills()
    if len(canonical) < cold_min or not store.ready:  # 기본 2: 평가 질의(보이는 기술 2개 이상)와 같은 경로
        return cold_start_response()

    # Explore — 2026-10-07: 후보를 공고 스킬 mean-pool 로 생성 (C1 변경). 직군은 후보를 뽑기 전에 적용
    cands = _skillmean_candidates(canonical, store, neo4j, top_k=50, category=cat)
    if not cands:
        return cold_start_response()

    result = neo4j.run(
        """
        MATCH (j:Job)-[:REQUIRES|PREFERS]->(s:Skill)
        WHERE j.job_id IN $job_ids
        WITH j, collect(DISTINCT s.name) AS job_skills
        RETURN j.job_id AS job_id, j.title AS title,
               j.category AS category, j.company AS company,
               j.salary_range AS salary_range, job_skills
        """,
        job_ids=[j for j, _ in cands],
    )
    jobs_data = [dict(r) for r in result]
    _enrich_job_match_fields(jobs_data, user_set)

    # RD 재랭킹 (Exploit). 동점은 job_id 오름차순 (평가 rank 와 같은 규칙)
    idf_of = _job_skill_index(store, neo4j)[3]   # 캐시됨
    rd = _role_direction_rerank(canonical, cands, neo4j, weights={s: idf_of(s) for s in canonical})
    sim = dict(cands)   # 1단계 기술 벡터 코사인 (화면 표시용, 2026-11-12 gnn_score 대체)
    for j in jobs_data:
        j["score"], j["role_fit"] = rd.get(j["job_id"], (0.0, 0.0))
        j["sim"] = sim.get(j["job_id"])
    jobs_data.sort(key=lambda x: (-x["score"], x["job_id"]))

    # 2026-11-12: 상위 결과의 절반 이상이 겹치는 스킬 0개면 안내 (순위는 그대로)
    # 2026-11-19: 직군 없이도 안내 (Excel·PowerPoint 같은 입력은 직군 없이도 겹치는 공고가 거의 없음). 필드 이름은 호환 때문에 유지
    top = _dedup_reposts(jobs_data)[:req.top_k]
    no_overlap = sum(1 for j in top if not j.get("match_count"))
    if not top:
        category_note = empty_note
    elif no_overlap * 2 >= len(top):
        category_note = (f"{f'{cat!r} 직군 ' if cat else ''}공고 중 입력한 스킬과 겹치는 공고가 적습니다 "
                         f"({len(top)}개 중 {no_overlap}개는 겹치는 스킬 없음). 관련성이 낮을 수 있습니다.")
    else:
        category_note = None

    # C12: trained=False (mock 임베딩) 시 클라이언트에 명시
    trained_flag = (store.meta.trained if store.meta else None)
    return {
        "jobs": top,
        "mode": "gnn",
        "retrieval": "hyb_skill_mean+role_direction",   # 2026-10-22: HYB 스킬 mean-pool 후보 → 직무 방향성 재정렬
        "matched_skills": canonical,
        "category_note": category_note,
        "skill_note": _skill_note(len(canonical), cat),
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
