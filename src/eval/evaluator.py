"""
Leave-one-out 평가 + 전체 Ablation 실행기
"""

import logging
import random
from typing import Optional

import numpy as np
from neo4j import Driver

from src.eval.metrics import compute_all_metrics, average_metrics
from src.eval.baselines import (
    _fetch_all_jobs,
    retrieve_v1_keyword,
    retrieve_v2_jaccard,
    retrieve_v3_weighted_jaccard,
    retrieve_v4_gnn,
)
from src.phase1.skill_normalizer import SkillNormalizer

logger = logging.getLogger(__name__)


# ── Leave-one-out 평가 ────────────────────────────────────────────────────────

def leave_one_out_eval(
    driver: Driver,
    store,
    normalizer: SkillNormalizer,
    n_samples: int = 50,
    k_list: list[int] = [1, 5, 10],
    seed: int = 42,
    smart_relevant: bool = True,         # C7/C15: default ON. category + Jaccard ≥ 0.3 필터 (inflated relevant 차단). False = legacy inflated
    jaccard_threshold: float = 0.3,
) -> dict:
    """
    Leave-one-out 스킬 마스킹 평가:
    1. 랜덤 공고 n개 선택
    2. 공고의 스킬 중 1개 마스킹 (held-out)
    3. 나머지 스킬로 추천 → 마스킹된 스킬을 요구하는 공고가 Top-K에 등장하는지

    smart_relevant=True (C7 차단):
      relevant = {같은 category} ∩ {held-out 보유} ∩ {Jaccard(query, j) ≥ threshold}
      → "Python" 같은 흔한 스킬 held-out 시 inflated Recall 차단

    [학습 후 검증 항목 — B1, B2, B3]
    본 함수의 출력 metric 은 다음 조건들이 모두 만족돼야 신뢰 가능:
      B1-1 : (company × title_template) group 중복률 측정 후 group split 효과 정량화
      B1-2 : --legacy-split vs default group split metric 격차 측정
      B1-3 : --legacy-eval vs smart_relevant metric 격차 측정 (Python 등 흔한 스킬 inflated 정도)
      B2-3 : Link BCE val loss curve — early stopping 이 의미 있는 신호인지
      B2-4 : BCE 학습 후 (job_emb, skill_emb) cosine alignment 품질
      B2-5 : V4 vs V2 ablation 실제 격차 — GNN cached embedding 의 유의미한 gain
      B3-8 : random negative sampling false negative 비율 (popularity-aware 미적용 영향)
    위는 모두 실 학습 + 평가 실행 결과로만 확정 가능. 코드 정적 분석 단계에서는 답할 수 없음.
    """
    random.seed(seed)
    np.random.seed(seed)

    with driver.session() as session:
        all_jobs = _fetch_all_jobs(session)

    # 스킬 2개 이상인 공고만 대상
    eligible = [j for j in all_jobs if len(j["skills_set"]) >= 2]
    if not eligible:
        logger.warning("Leave-one-out: 적합한 공고 없음")
        return {}

    samples = random.sample(eligible, min(n_samples, len(eligible)))

    results_v1, results_v2, results_v3, results_v4 = [], [], [], []

    for job in samples:
        skills_list = list(job["skills_set"])
        held_out = random.choice(skills_list)
        query_skills = [s for s in skills_list if s != held_out]

        # held-out 스킬을 포함하는 공고들이 정답
        if smart_relevant:
            from src.phase4.splitter import loo_relevant_smart
            relevant_jobs = loo_relevant_smart(
                held_out_skill=held_out,
                query_job=job,
                all_jobs=all_jobs,
                jaccard_threshold=jaccard_threshold,
            )
        else:
            relevant_jobs = {j["job_id"] for j in all_jobs if held_out in j["skills_set"]}

        if not relevant_jobs:
            continue

        # 정규화
        canonical = normalizer.normalize_skill_list(query_skills)
        if not canonical:
            continue

        r1 = retrieve_v1_keyword(canonical, all_jobs, top_k=10)
        r2 = retrieve_v2_jaccard(canonical, all_jobs, top_k=10)
        r3 = retrieve_v3_weighted_jaccard(canonical, all_jobs, top_k=10)
        r4 = retrieve_v4_gnn(canonical, store, all_jobs, top_k=10)

        for results_list, rec in [
            (results_v1, r1), (results_v2, r2),
            (results_v3, r3), (results_v4, r4),
        ]:
            metrics = compute_all_metrics(rec, relevant_jobs, ks=k_list)
            results_list.append(metrics)

    # C8: V3 ≡ V2 검출 — PREFERS 데이터 부재 시 두 baseline은 산술적으로 동일
    v2_m = average_metrics(results_v2)
    v3_m = average_metrics(results_v3)
    v3_equals_v2 = all(
        abs(v2_m.get(k, 0) - v3_m.get(k, 0)) < 1e-9 for k in v2_m
    )
    notes = []
    if v3_equals_v2:
        notes.append(
            "V3 ≡ V2: PREFERS 엣지 데이터 부재 → V3 가중치가 무의미. "
            "보고 시 V3 컬럼은 회색 처리 또는 제외 권장."
        )

    return {
        "n_samples": len(samples),
        "V1_keyword":          average_metrics(results_v1),
        "V2_jaccard":          v2_m,
        "V3_weighted_jaccard": v3_m,
        "V4_graphsage":        average_metrics(results_v4),
        "notes": notes,
    }


# ── 테스트케이스 기반 평가 ────────────────────────────────────────────────────

def testcase_eval(
    driver: Driver,
    store,
    normalizer: SkillNormalizer,
    k_list: list[int] = [1, 5, 10],
    strict_relevant: bool = True,         # A3-2: True 시 relevant_skills 전부 보유 + 카테고리 일치 요구
) -> dict:
    """
    수동 구성 테스트케이스 30개로 Ablation 평가.

    A3-2 수정: strict_relevant=True (default) 시 relevant 정의 강화:
        relevant_skills ⊆ job.skills_set  (1개만 겹쳐도 relevant 였던 기존 정의 폐기)
    strict_relevant=False 시 기존 관대한 정의 (1개 겹침).
    """
    from src.eval.test_cases import TEST_CASES

    with driver.session() as session:
        all_jobs = _fetch_all_jobs(session)

    results: dict[str, dict] = {
        "V1_keyword": [], "V2_jaccard": [],
        "V3_weighted_jaccard": [], "V4_graphsage": [],
    }
    case_details = []

    for tc in TEST_CASES:
        user_skills = tc["user_skills"]
        relevant_skills = set(tc["relevant_skills"])

        if not user_skills:
            # edge_04: 빈 스킬 → 오류 없이 빈 결과
            case_details.append({
                "id": tc["id"], "type": tc["type"],
                "description": tc["description"],
                "result": "skipped (empty skills)",
            })
            continue

        # 정규화
        canonical = normalizer.normalize_skill_list(user_skills)
        if not canonical:
            case_details.append({
                "id": tc["id"], "type": tc["type"],
                "description": tc["description"],
                "result": "skipped (no canonical skills after normalization)",
            })
            continue

        # A3-2: strict 모드 — relevant_skills 전부 보유한 공고만. 기존(default False)은 1개 겹침.
        if strict_relevant:
            relevant_jobs = {
                j["job_id"] for j in all_jobs
                if relevant_skills.issubset(j["skills_set"])
            }
        else:
            relevant_jobs = {
                j["job_id"] for j in all_jobs
                if j["skills_set"] & relevant_skills
            }

        if not relevant_jobs:
            case_details.append({
                "id": tc["id"], "type": tc["type"],
                "description": tc["description"],
                "result": "skipped (no relevant jobs in DB)",
            })
            continue

        r1 = retrieve_v1_keyword(canonical, all_jobs, top_k=10)
        r2 = retrieve_v2_jaccard(canonical, all_jobs, top_k=10)
        r3 = retrieve_v3_weighted_jaccard(canonical, all_jobs, top_k=10)
        r4 = retrieve_v4_gnn(canonical, store, all_jobs, top_k=10)

        detail = {
            "id": tc["id"],
            "type": tc["type"],
            "description": tc["description"],
            "user_skills_canonical": canonical,
            "relevant_jobs_count": len(relevant_jobs),
            "scores": {},
        }

        for key, rec in [
            ("V1_keyword", r1), ("V2_jaccard", r2),
            ("V3_weighted_jaccard", r3), ("V4_graphsage", r4),
        ]:
            m = compute_all_metrics(rec, relevant_jobs, ks=k_list)
            results[key].append(m)
            detail["scores"][key] = m

        case_details.append(detail)

    return {
        "n_cases": len(TEST_CASES),
        "evaluated": sum(1 for d in case_details if "scores" in d),
        "averages": {k: average_metrics(v) for k, v in results.items()},
        "details": case_details,
    }
