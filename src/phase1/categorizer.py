"""
Phase 1 - Step 2: Job Title / Role → 7개 IT 카테고리 분류
카테고리: ML/AI, Backend, Frontend, DevOps, Data, Mobile, Security

우선순위: Role 키워드 > Job Title 키워드 > Unknown
"""

import json
import logging
import re
from pathlib import Path

import pandas as pd

from src.common.dataset_schema import JOB_TITLE, ROLE

logger = logging.getLogger(__name__)

RULES_PATH = Path(__file__).parent.parent.parent / "config" / "category_rules.json"


def load_rules(path: Path = RULES_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).lower().strip())


def _match_keywords(text: str, keywords: list[str]) -> bool:
    text_norm = _normalize(text)
    return any(kw in text_norm for kw in keywords)


def classify_single(job_title: str, role: str, rules: dict) -> str:
    """단일 공고를 카테고리로 분류. Role 우선, 이후 Job Title."""
    category_rules = rules["rules"]

    # Role 기준 먼저
    for category, kw_dict in category_rules.items():
        if _match_keywords(role, kw_dict["role_keywords"]):
            return category

    # Job Title 기준 폴백
    for category, kw_dict in category_rules.items():
        if _match_keywords(job_title, kw_dict["title_keywords"]):
            return category

    return "Unknown"


def categorize_jobs(df: pd.DataFrame, rules_path: Path = RULES_PATH) -> pd.DataFrame:
    rules = load_rules(rules_path)

    df = df.copy()
    df["category"] = df.apply(
        lambda row: classify_single(
            str(row.get(JOB_TITLE, "")),
            str(row.get(ROLE, "")),
            rules,
        ),
        axis=1,
    )

    total = len(df)
    unknown = (df["category"] == "Unknown").sum()
    it_count = total - unknown
    dist = df["category"].value_counts().to_dict()

    logger.info(f"카테고리 분류 완료: IT {it_count}건 / Unknown(비IT) {unknown}건")
    logger.info(f"분류 분포: {dist}")

    return df
