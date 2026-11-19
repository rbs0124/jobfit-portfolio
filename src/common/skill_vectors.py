"""
스킬 임베딩 mean-pool 벡터 — 평가(src/eval/baselines.py V4_skillmean*)와 서빙(src/api/routers/jobs.py /jobs/match)이
같은 계산을 쓰도록 한 곳에 둔다.

2026-10-07 (C1 변경): 공고를 GNN job 임베딩 대신 '그 공고 스킬 임베딩의 mean-pool' 로 표현.
  - 사용자(질의)와 공고를 같은 방식 · 같은 공간에서 비교 (기존: 질의=스킬 mean, 공고=GNN job 임베딩 → 정렬 불일치,
    자기 검색 순위 중앙값 수백 위 — results/COMPARISON_kaggle_vs_merged_20261006.md 4·8·9절)
  (2026-11-20: 이 방식을 쓰던 real_pool 실공고 매칭은 화면에서 안 써서 삭제)
각 스킬 행을 L2 정규화한 뒤 평균하고, 결과를 다시 L2 정규화한다 (norm 큰 희소 스킬이 평균을 지배하지 않게).
"""
from __future__ import annotations

from collections.abc import Iterable

import numpy as np


def unit_rows(arr: np.ndarray) -> np.ndarray:
    return arr / (np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9)


def skill_mean(unit_skill_arr: np.ndarray, skill_to_idx: dict[str, int], names: Iterable[str],
               weights: dict[str, float] | None = None) -> np.ndarray | None:
    """unit_rows 로 정규화된 스킬 임베딩에서 names 의 mean-pool (L2 정규화). 매핑되는 스킬이 없으면 None.
    weights: 스킬별 가중치 (없으면 1). 2026-11-19 서비스 질의의 희소성(IDF) 가중 — scripts/eval_rank_tweaks.py 안 B."""
    names = [s for s in names if s in skill_to_idx]
    if not names:
        return None
    w = np.array([weights.get(s, 1.0) if weights else 1.0 for s in names], dtype=unit_skill_arr.dtype)
    v = (w[:, None] * unit_skill_arr[[skill_to_idx[s] for s in names]]).sum(axis=0)
    return v / (np.linalg.norm(v) + 1e-9)
