"""
Phase 1 - Step 2: Job Title / Role → 7개 IT 카테고리 분류
카테고리: ML/AI, Backend, Frontend, DevOps, Data, Mobile, Security

우선순위: Role 키워드 > Job Title 키워드 > Unknown

v0.2 변경점
  - 키워드 매칭을 '단어 경계' 기준으로 변경. 기존 부분문자열 매칭은
    'ml ' → "HTML developer" 를 ML/AI 로, 'ios' → "scenarios" 를 Mobile 로 오분류.
  - 범용 직무명(예: "Software Engineer") 보정: category_rules.json 의 generic_title_keywords 로만
    분류된 공고는 skill_hints 로 스킬 기반 재분류 (실데이터 병합 시 SWE 공고가 전부 Backend 로
    쏠리는 문제 완화). 설정이 없으면 기존 동작과 동일.
"""

import json
import logging
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd

from src.common.dataset_schema import JOB_TITLE, ROLE, SKILLS

logger = logging.getLogger(__name__)

RULES_PATH = Path(__file__).parent.parent.parent / "config" / "category_rules.json"


def load_rules(path: Path = RULES_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).lower().strip())


@lru_cache(maxsize=4096)
def _kw_pattern(kw: str) -> re.Pattern:
    kw = kw.strip().lower()
    return re.compile(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])")


def _matched_keyword(text: str, keywords: list[str]) -> str | None:
    text_norm = _normalize(text)
    for kw in keywords:
        if kw.strip() and _kw_pattern(kw).search(text_norm):
            return kw
    return None


def _match_keywords(text: str, keywords: list[str]) -> bool:
    return _matched_keyword(text, keywords) is not None


def _skill_hint_category(skills_text: str, rules: dict) -> str | None:
    hints: dict = rules.get("skill_hints") or {}
    if not hints or not skills_text:
        return None
    text = _normalize(skills_text)
    scores = {cat: sum(1 for kw in kws if _kw_pattern(kw).search(text)) for cat, kws in hints.items()}
    if not scores:
        return None
    best = max(scores.values())
    winners = [c for c, v in scores.items() if v == best]
    min_hits = int(rules.get("skill_hint_min_hits", 2))
    if best >= min_hits and len(winners) == 1:
        return winners[0]
    return None


def classify_single(job_title: str, role: str, rules: dict, skills_text: str = "") -> str:
    """단일 공고를 카테고리로 분류. Role 우선, 이후 Job Title, 범용 직무명이면 스킬 힌트로 보정."""
    category_rules = rules["rules"]

    for category, kw_dict in category_rules.items():
        if _match_keywords(role, kw_dict["role_keywords"]):
            return category

    generic = [g.lower() for g in rules.get("generic_title_keywords", [])]
    for category, kw_dict in category_rules.items():
        kw = _matched_keyword(job_title, kw_dict["title_keywords"])
        if kw:
            if kw.strip().lower() in generic:
                hinted = _skill_hint_category(skills_text, rules)
                if hinted:
                    return hinted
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
            str(row.get(SKILLS, "")),
        ),
        axis=1,
    )

    total = len(df)
    unknown = (df["category"] == "Unknown").sum()
    logger.info(f"카테고리 분류 완료: IT {total - unknown}건 / Unknown(비IT) {unknown}건")
    logger.info(f"분류 분포: {df['category'].value_counts().to_dict()}")
    return df
