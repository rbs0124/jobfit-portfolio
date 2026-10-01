"""
평가 지표: Precision@K, Recall@K, NDCG@K
"""

import math
import numpy as np


def precision_at_k(recommended: list, relevant: set, k: int) -> float:
    """Precision@K: 상위 K개 중 관련 항목 비율."""
    top_k = recommended[:k]
    hits = sum(1 for item in top_k if item in relevant)
    return hits / k if k > 0 else 0.0


def recall_at_k(recommended: list, relevant: set, k: int) -> float:
    """Recall@K: 전체 관련 항목 중 Top-K에서 찾은 비율."""
    if not relevant:
        return 0.0
    top_k = recommended[:k]
    hits = sum(1 for item in top_k if item in relevant)
    return hits / len(relevant)


def dcg_at_k(recommended: list, relevant: set, k: int) -> float:
    """Discounted Cumulative Gain@K."""
    dcg = 0.0
    for i, item in enumerate(recommended[:k], 1):
        if item in relevant:
            dcg += 1.0 / math.log2(i + 1)
    return dcg


def ndcg_at_k(recommended: list, relevant: set, k: int) -> float:
    """Normalized DCG@K."""
    ideal = sorted([1] * min(len(relevant), k) + [0] * max(k - len(relevant), 0), reverse=True)
    idcg = sum(rel / math.log2(i + 2) for i, rel in enumerate(ideal))
    if idcg == 0:
        return 0.0
    return dcg_at_k(recommended, relevant, k) / idcg


def compute_all_metrics(recommended: list, relevant: set, ks: list[int] = [1, 5, 10]) -> dict:
    """여러 K에 대한 전체 지표 한 번에 계산."""
    results = {}
    for k in ks:
        results[f"P@{k}"] = round(precision_at_k(recommended, relevant, k), 4)
        results[f"R@{k}"] = round(recall_at_k(recommended, relevant, k), 4)
        results[f"NDCG@{k}"] = round(ndcg_at_k(recommended, relevant, k), 4)
    return results


def average_metrics(all_results: list[dict]) -> dict:
    """여러 쿼리 결과를 평균 내기."""
    if not all_results:
        return {}
    keys = all_results[0].keys()
    return {k: round(float(np.mean([r[k] for r in all_results])), 4) for k in keys}
