"""
Leave-one-out 평가 + 테스트케이스 Ablation 실행기

v0.2 변경점 (평가 신뢰성)
  [재현성]
  - 숨길 스킬 선택 시 sorted(skills_set) 사용. 기존 list(set) 은 Python 해시 랜덤화 때문에
    random.seed(42) 를 걸어도 실행마다 다른 스킬이 숨겨졌음.
  - 공고 순서는 _fetch_all_jobs 의 ORDER BY job_id 로 고정.
  [평가 풀 — pool_mode]
  - "legacy": 기존과 동일 (전체 공고가 후보, 질의 공고 자신과 복제 공고 포함). 비교용.
  - "dedup" (기본): (카테고리, 스킬셋) 대표 1건씩만 후보로 두고, 질의 공고와 스킬셋이 같은 공고는 전부 제외.
    → 템플릿 복제 수천 건이 상위 10개를 채우던 '평가 템플릿 누수' 차단.
  [정답 정의]
  - jaccard_threshold=0.3 (기존) 은 정답 자체를 Jaccard 로 정의 → V2 에 유리한 순환 구조.
    jaccard_threshold=0.0 (= 같은 카테고리 + 숨긴 스킬 보유) 를 같이 보고할 것.
  [질의 범위 — query_scope]
  - "all": 전체 공고에서 질의 샘플링 (기존)
  - "val": 학습 때 검증 그룹이었던 공고에서만 질의 샘플링 (models/split_info.json 필요)
    → '처음 보는 템플릿' 일반화 측정용.
  [기타]
  - V4_pure (재정렬 없는 GNN 순위) 추가
  - n_evaluated / skip 사유 보고
  - node_id_map ↔ 현재 Neo4j 공고 정합성 검사
"""

from __future__ import annotations

import json
import logging
import random
from collections import Counter

import numpy as np
from neo4j import Driver

from src.eval.metrics import compute_all_metrics, average_metrics
from src.eval.baselines import (
    _fetch_all_jobs,
    retrieve_v1_keyword,
    retrieve_v2_jaccard,
    retrieve_v3_weighted_jaccard,
    retrieve_v4_gnn,
    retrieve_v4_pure,
    retrieve_v4_skillmean,
    retrieve_v4_skillmean_rr,
)
from src.phase1.skill_normalizer import SkillNormalizer

logger = logging.getLogger(__name__)

METHODS = ["V1_keyword", "V2_jaccard", "V3_weighted_jaccard", "V4_graphsage", "V4_pure",
           "V4_skillmean", "V4_skillmean_rr"]


def _retrieve_all(canonical: list[str], store, pool: list[dict], top_k: int = 10) -> dict[str, list[str]]:
    return {
        "V1_keyword": retrieve_v1_keyword(canonical, pool, top_k=top_k),
        "V2_jaccard": retrieve_v2_jaccard(canonical, pool, top_k=top_k),
        "V3_weighted_jaccard": retrieve_v3_weighted_jaccard(canonical, pool, top_k=top_k),
        "V4_graphsage": retrieve_v4_gnn(canonical, store, pool, top_k=top_k),
        "V4_pure": retrieve_v4_pure(canonical, store, pool, top_k=top_k),
        "V4_skillmean": retrieve_v4_skillmean(canonical, store, pool, top_k=top_k),
        "V4_skillmean_rr": retrieve_v4_skillmean_rr(canonical, store, pool, top_k=top_k),
    }


def check_store_consistency(store, all_jobs: list[dict]) -> dict:
    """학습 시점 node_id_map 과 현재 Neo4j 공고 집합 비교. 불일치면 V4 평가 무효."""
    if not getattr(store, "ready", False):
        return {"ok": False, "reason": "GNN 모델 미로딩"}
    job_map = store.node_id_map.get("job", {})
    current = {j["job_id"] for j in all_jobs}
    missing = len(current - job_map.keys())
    extra = len(job_map.keys() - current)
    info = {
        "ok": missing == 0,
        "neo4j_jobs_with_skills": len(current),
        "model_jobs": len(job_map),
        "neo4j_jobs_not_in_model": missing,
        "model_jobs_not_in_neo4j": extra,
    }
    if missing:
        logger.error(f"node_id_map 불일치: 현재 Neo4j 공고 {missing}건이 모델에 없음 → Phase4 재학습 필요. {info}")
    elif extra:
        logger.warning(f"모델에만 있는 공고 {extra}건 (스킬 없는 공고일 수 있음): {info}")
    return info


def _load_val_job_ids() -> set[str] | None:
    from src.common.project_config import get_models_dir
    p = get_models_dir() / "split_info.json"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        info = json.load(f)
    if info.get("split") != "group" or not info.get("val_job_ids"):
        return None
    return set(info["val_job_ids"])


def _dedup_representatives(all_jobs: list[dict]) -> dict[tuple, dict]:
    """(category, 스킬셋) 별 대표 공고 1건 (job_id 가장 작은 것)."""
    reps: dict[tuple, dict] = {}
    for j in all_jobs:  # job_id 오름차순
        key = (j.get("category"), frozenset(j["skills_set"]))
        if key not in reps:
            reps[key] = j
    return reps


# ── Leave-one-out 평가 ────────────────────────────────────────────────────────

def leave_one_out_eval(
    driver: Driver,
    store,
    normalizer: SkillNormalizer,
    n_samples: int = 50,
    k_list: list[int] = [1, 5, 10],
    seed: int = 42,
    smart_relevant: bool = True,
    jaccard_threshold: float = 0.3,
    pool_mode: str = "dedup",          # "dedup" | "legacy"
    query_scope: str = "all",          # "all" | "val"
) -> dict:
    """
    Leave-one-out 스킬 마스킹 평가.
      1. 스킬 2개 이상 공고 중 n개 샘플링 (query_scope 범위)
      2. 스킬 1개 숨김 → 나머지로 추천
      3. 정답 = 같은 카테고리 ∩ 숨긴 스킬 보유 ∩ Jaccard(질의 원본, 공고) ≥ threshold
         (smart_relevant=False 면 숨긴 스킬 보유 공고 전부 — legacy)
    """
    if pool_mode not in ("dedup", "legacy"):
        raise ValueError(f"pool_mode={pool_mode}")
    rng = random.Random(seed)
    np.random.seed(seed)

    with driver.session() as session:
        all_jobs = _fetch_all_jobs(session)

    consistency = check_store_consistency(store, all_jobs)

    eligible = [j for j in all_jobs if len(j["skills_set"]) >= 2]
    if query_scope == "val":
        val_ids = _load_val_job_ids()
        if val_ids is None:
            raise FileNotFoundError(
                "query_scope='val' 인데 group split 의 split_info.json 이 없음 — v0.2 Phase4 (group split) 로 재학습 필요"
            )
        eligible = [j for j in eligible if j["job_id"] in val_ids]
    if not eligible:
        logger.warning("Leave-one-out: 적합한 공고 없음")
        return {}

    samples = rng.sample(eligible, min(n_samples, len(eligible)))
    reps = _dedup_representatives(all_jobs) if pool_mode == "dedup" else None

    results: dict[str, list[dict]] = {m: [] for m in METHODS}
    skipped: Counter = Counter()
    relevant_sizes, pool_sizes, upper = [], [], []

    from src.phase4.splitter import loo_relevant_smart

    for job in samples:
        skills_list = sorted(job["skills_set"])
        held_out = rng.choice(skills_list)
        query_skills = [s for s in skills_list if s != held_out]

        if pool_mode == "dedup":
            q_full = frozenset(job["skills_set"])
            pool = [r for (cat, ss), r in reps.items() if ss != q_full]
            candidates_for_relevance = pool
        else:
            pool = all_jobs
            candidates_for_relevance = all_jobs

        if smart_relevant:
            relevant_jobs = loo_relevant_smart(
                held_out_skill=held_out, query_job=job,
                all_jobs=candidates_for_relevance, jaccard_threshold=jaccard_threshold,
            )
        else:
            relevant_jobs = {j["job_id"] for j in candidates_for_relevance
                             if held_out in j["skills_set"] and j["job_id"] != job["job_id"]}

        if not relevant_jobs:
            skipped["no_relevant"] += 1
            continue

        canonical = normalizer.normalize_skill_list(query_skills)
        if not canonical:
            skipped["no_canonical"] += 1
            continue

        recs = _retrieve_all(canonical, store, pool, top_k=max(k_list))
        for m in METHODS:
            results[m].append(compute_all_metrics(recs[m], relevant_jobs, ks=k_list))
        relevant_sizes.append(len(relevant_jobs))
        pool_sizes.append(len(pool))
        upper.append({f"P@{k}": min(len(relevant_jobs), k) / k for k in k_list})

    averaged = {m: average_metrics(results[m]) for m in METHODS}
    notes = []
    v2_m, v3_m = averaged["V2_jaccard"], averaged["V3_weighted_jaccard"]
    if v2_m and all(abs(v2_m.get(k, 0) - v3_m.get(k, 0)) < 1e-9 for k in v2_m):
        notes.append("V3 ≡ V2: PREFERS 엣지 부재 또는 질의 공고에 PREFERS 없음 → V3 가중치 무의미.")
    n_eval = len(results["V2_jaccard"])
    if n_eval < 20:
        notes.append(f"평가된 질의가 {n_eval}건뿐 — 수치 변동이 큼. --loo-samples 를 늘릴 것.")
    if not consistency.get("ok", False):
        notes.append(f"V4 평가 무효 가능: 모델-그래프 불일치 {consistency}")

    return {
        "protocol": {
            "pool_mode": pool_mode, "query_scope": query_scope,
            "smart_relevant": smart_relevant, "jaccard_threshold": jaccard_threshold, "seed": seed,
        },
        "n_samples": len(samples),
        "n_evaluated": n_eval,
        "skipped": dict(skipped),
        "avg_relevant_size": round(float(np.mean(relevant_sizes)), 1) if relevant_sizes else 0,
        "avg_pool_size": round(float(np.mean(pool_sizes)), 1) if pool_sizes else 0,
        # 정답 수가 k 보다 적으면 P@k 최대값이 1 미만 → 해석 기준 (dedup 풀에서 특히 중요)
        "P@k_upper_bound": average_metrics(upper),
        **averaged,
        "store_consistency": consistency,
        "notes": notes,
    }


# ── 테스트케이스 기반 평가 ────────────────────────────────────────────────────

def testcase_eval(
    driver: Driver,
    store,
    normalizer: SkillNormalizer,
    k_list: list[int] = [1, 5, 10],
    strict_relevant: bool = True,
    require_category: bool = False,
) -> dict:
    """
    수동 구성 테스트케이스 Ablation.
      strict_relevant=True : relevant_skills 를 전부 보유한 공고만 정답 (False: 1개 이상 겹침)
      require_category=True: 정답 공고의 category == target_category 도 요구
    """
    from src.eval.test_cases import TEST_CASES

    with driver.session() as session:
        all_jobs = _fetch_all_jobs(session)

    results: dict[str, list[dict]] = {m: [] for m in METHODS}
    case_details = []

    for tc in TEST_CASES:
        base = {"id": tc["id"], "type": tc["type"], "description": tc["description"]}
        user_skills = tc["user_skills"]
        relevant_skills = set(tc["relevant_skills"])

        if not user_skills:
            case_details.append({**base, "result": "skipped (empty skills)"})
            continue
        canonical = normalizer.normalize_skill_list(user_skills)
        if not canonical:
            case_details.append({**base, "result": "skipped (no canonical skills after normalization)"})
            continue

        target_cat = tc.get("target_category")

        def _is_rel(j):
            ok = relevant_skills.issubset(j["skills_set"]) if strict_relevant else bool(j["skills_set"] & relevant_skills)
            if ok and require_category and target_cat:
                ok = j.get("category") == target_cat
            return ok

        relevant_jobs = {j["job_id"] for j in all_jobs if _is_rel(j)}
        if not relevant_jobs:
            unknown = sorted(relevant_skills - set(getattr(normalizer, "canonical_skills", []) or []))
            reason = "skipped (no relevant jobs in DB)"
            if unknown:
                reason += f" — 표준 스킬에 없는 relevant_skills: {unknown}"
            case_details.append({**base, "result": reason})
            continue

        recs = _retrieve_all(canonical, store, all_jobs, top_k=max(k_list))
        detail = {**base, "user_skills_canonical": canonical,
                  "relevant_jobs_count": len(relevant_jobs), "scores": {}}
        for m in METHODS:
            met = compute_all_metrics(recs[m], relevant_jobs, ks=k_list)
            results[m].append(met)
            detail["scores"][m] = met
        case_details.append(detail)

    return {
        "n_cases": len(TEST_CASES),
        "evaluated": sum(1 for d in case_details if "scores" in d),
        "protocol": {"strict_relevant": strict_relevant, "require_category": require_category},
        "averages": {m: average_metrics(v) for m, v in results.items()},
        "details": case_details,
    }
