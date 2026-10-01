"""
정직한 평가용 Stratified Group Split + IDF-weighted relevant.

기존 trainer._split_edges() 의 random shuffle 은 (job, skill) pair 단위 → 같은 job 의
여러 skill 이 train·val 양쪽에 등장 (intra-node leakage). 추가로 Kaggle 데이터의
(company, title 템플릿) 중복 → template leakage.

본 모듈:
  1) stratified_group_split: (company, title_template) 단위 group split + category stratification
  2) loo_relevant_smart:   LOO relevant 를 (같은 category) + (Jaccard ≥ threshold) 로 강화
  3) recall_at_k / mrr / ndcg_at_k: 순위 기반 지표

Trade-off:
  - 기존 metric 대비 30~60% 하락 가능. 정직한 baseline → 논문 신뢰성.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

logger = logging.getLogger(__name__)


# ── Group ID 생성 ───────────────────────────────────────────────────────
def _title_template_key(title: str) -> str:
    """'Senior Backend Engineer (Seoul)' → 'backend engineer'."""
    if not title:
        return ""
    t = re.sub(r"\([^)]*\)", "", title).strip().lower()
    t = re.sub(r"\b(senior|junior|lead|principal|staff|sr|jr|entry|chief|head)\b", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def job_group_id(company: str | None, title: str | None) -> str:
    """(company, title_template) → 16자 안정 hash."""
    key = f"{(company or '').strip().lower()}::{_title_template_key(title or '')}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


# ── Split ──────────────────────────────────────────────────────────────
@dataclass
class SplitResult:
    train_idx: np.ndarray
    val_idx:   np.ndarray
    n_groups_train: int
    n_groups_val:   int
    leakage_verified: bool


def stratified_group_split(
    edges_job_idx:  list[int],
    edges_skill_idx: list[int],
    job_groups:      list[str],
    job_categories:  list[str],
    val_ratio: float = 0.2,
    seed: int = 42,
) -> SplitResult:
    """
    엣지 level 인덱스를 group(company+title) + category 기준으로 분할.

    수학적 보장:
        ∀ group g : edges(g) ⊂ train  ∨  edges(g) ⊂ val
    """
    n_edges = len(edges_job_idx)
    if n_edges == 0:
        raise ValueError("엣지 0개 — 분할 불가")

    edge_group = np.array([job_groups[j]    for j in edges_job_idx])
    edge_cat   = np.array([job_categories[j] for j in edges_job_idx])

    n_splits = max(2, int(round(1.0 / val_ratio)))
    sgkf = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    train_idx, val_idx = next(iter(sgkf.split(
        X=np.zeros(n_edges), y=edge_cat, groups=edge_group,
    )))

    # group leakage 강제 검증
    tr_groups = set(edge_group[train_idx].tolist())
    va_groups = set(edge_group[val_idx].tolist())
    overlap = tr_groups & va_groups
    if overlap:
        raise RuntimeError(
            f"Group leakage 발생: {len(overlap)}개 group이 train·val 양쪽 → 분할 알고리즘 버그"
        )

    logger.info(
        f"GroupSplit OK: train_edges={len(train_idx)}, val_edges={len(val_idx)}, "
        f"train_groups={len(tr_groups)}, val_groups={len(va_groups)}, overlap=0"
    )
    logger.info(f"  train cat: {dict(Counter(edge_cat[train_idx].tolist()))}")
    logger.info(f"  val cat:   {dict(Counter(edge_cat[val_idx].tolist()))}")

    return SplitResult(
        train_idx=train_idx, val_idx=val_idx,
        n_groups_train=len(tr_groups), n_groups_val=len(va_groups),
        leakage_verified=True,
    )


# ── LOO Relevant 강화 + 순위 metric ───────────────────────────────────
def compute_skill_idf(all_jobs: list[dict]) -> dict[str, float]:
    """전역 IDF: 흔한 스킬일수록 낮은 가중치."""
    n_total = len(all_jobs)
    df: dict[str, int] = {}
    for j in all_jobs:
        for s in j.get("skills_set", set()):
            df[s] = df.get(s, 0) + 1
    return {
        s: float(math.log((n_total + 1) / (cnt + 1)) + 1.0)
        for s, cnt in df.items()
    }


def loo_relevant_smart(
    held_out_skill: str,
    query_job:      dict,
    all_jobs:       list[dict],
    jaccard_threshold: float = 0.3,
) -> set[str]:
    """
    Leave-one-out relevant 3중 필터:
      ① 같은 category
      ② held_out_skill 보유
      ③ query_job 과 skill set Jaccard ≥ threshold
    → 흔한 스킬 held-out 시 inflated relevant 차단
    """
    q_skills = query_job.get("skills_set", set())
    if not q_skills:
        return set()
    q_cat = query_job.get("category")
    relevant = set()
    for j in all_jobs:
        if j["job_id"] == query_job["job_id"]:
            continue
        if j.get("category") != q_cat:
            continue
        j_skills = j.get("skills_set", set())
        if held_out_skill not in j_skills:
            continue
        inter = len(q_skills & j_skills)
        union = len(q_skills | j_skills)
        if union > 0 and inter / union >= jaccard_threshold:
            relevant.add(j["job_id"])
    return relevant


def recall_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return len(set(retrieved[:k]) & relevant) / len(relevant)


def precision_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    return len(set(retrieved[:k]) & relevant) / k


def mrr(retrieved: list[str], relevant: set[str]) -> float:
    """Mean Reciprocal Rank — 첫 hit 위치의 역수."""
    for rank, doc_id in enumerate(retrieved, start=1):
        if doc_id in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    retrieved: list[str],
    relevant_with_gain: dict[str, float],
    k: int,
) -> float:
    """IDF-weighted nDCG — 희소 스킬 hit 시 더 큰 점수."""
    dcg = sum(
        relevant_with_gain.get(jid, 0.0) / math.log2(i + 2)
        for i, jid in enumerate(retrieved[:k])
    )
    ideal = sorted(relevant_with_gain.values(), reverse=True)[:k]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return dcg / idcg if idcg > 0 else 0.0
