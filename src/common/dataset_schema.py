"""
데이터셋 컬럼 스키마: 원본 컬럼명 → 내부 표준 컬럼명 매핑.
config/dataset_schema.json 수정만으로 다른 포맷 데이터셋 지원.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from src.common.project_config import load_paths_config

logger = logging.getLogger(__name__)

# 파이프라인 전역에서 사용하는 내부 컬럼명 (schema.json keys와 동일)
JOB_ID = "job_id"
JOB_TITLE = "job_title"
ROLE = "role"
SKILLS = "skills"
COMPANY = "company"
COMPANY_SIZE = "company_size"
JOB_DESCRIPTION = "job_description"
WORK_TYPE = "work_type"
EXPERIENCE = "experience"
QUALIFICATIONS = "qualifications"
SALARY_RANGE = "salary_range"
COUNTRY = "country"
JOB_POSTING_DATE = "job_posting_date"
COMPANY_PROFILE = "company_profile"


@lru_cache
def load_dataset_schema() -> dict:
    paths = load_paths_config()
    schema_path: Path = paths["dataset_schema_path"]
    if not schema_path.exists():
        raise FileNotFoundError(f"dataset_schema 없음: {schema_path}")
    with open(schema_path, encoding="utf-8") as f:
        return json.load(f)


def _pick_source_column(df_columns: set[str], candidates: list[str]) -> str | None:
    for name in candidates:
        if name in df_columns:
            return name
    return None


def apply_column_mapping(df: pd.DataFrame, schema: dict | None = None) -> pd.DataFrame:
    """
    원본 DataFrame 컬럼을 내부 표준명으로 rename.
    이미 내부명만 있으면 그대로 통과.
    """
    schema = schema or load_dataset_schema()
    columns_spec: dict[str, Any] = schema.get("columns", {})
    df = df.copy()
    rename_map: dict[str, str] = {}
    missing_required: list[str] = []

    for internal, spec in columns_spec.items():
        sources = spec.get("source", internal)
        if isinstance(sources, str):
            sources = [sources]
        if internal in df.columns:
            continue
        found = _pick_source_column(set(df.columns), list(sources))
        if found:
            rename_map[found] = internal
        elif spec.get("required", False):
            missing_required.append(f"{internal} (후보: {sources})")

    if missing_required:
        raise ValueError(
            "필수 컬럼 매핑 실패. config/dataset_schema.json의 source 목록을 확인하세요: "
            + ", ".join(missing_required)
        )

    if rename_map:
        df = df.rename(columns=rename_map)
        logger.info("컬럼 매핑 적용: %s", rename_map)

    return df


def get_min_skills_text_length(schema: dict | None = None) -> int:
    schema = schema or load_dataset_schema()
    return int(schema.get("filters", {}).get("min_skills_text_length", 5))
