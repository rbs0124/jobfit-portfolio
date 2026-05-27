"""
Phase 1 - Step 1: 데이터 로드 및 필터링
- CSV/Excel 로드
- dataset_schema.json 기준 컬럼 매핑
- NULL 스킬 제거, 중복 제거
"""

import logging
from pathlib import Path

import pandas as pd

from src.common.dataset_schema import (
    JOB_ID,
    JOB_TITLE,
    SKILLS,
    apply_column_mapping,
    get_min_skills_text_length,
    load_dataset_schema,
)

logger = logging.getLogger(__name__)


def load_raw_data(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if path.suffix in (".xlsx", ".xls"):
        df = pd.read_excel(path)
    elif path.suffix == ".csv":
        # E16: 한국 데이터 CSV는 cp949/euc-kr 인코딩인 경우 많음 → fallback
        for encoding in ("utf-8", "utf-8-sig", "cp949", "euc-kr"):
            try:
                df = pd.read_csv(path, encoding=encoding)
                logger.info(f"CSV 로드 성공: encoding={encoding}")
                break
            except (UnicodeDecodeError, LookupError):
                continue
        else:
            raise ValueError(
                f"CSV 인코딩 자동 감지 실패: {path}\n"
                "utf-8, utf-8-sig, cp949, euc-kr 모두 실패. "
                "파일 인코딩을 확인하세요."
            )
    else:
        raise ValueError(f"지원하지 않는 파일 형식: {path.suffix} (xlsx, xls, csv만 지원)")

    logger.info(f"원본 데이터 로드: {len(df)}건, {len(df.columns)}개 컬럼")
    schema = load_dataset_schema()
    df = apply_column_mapping(df, schema)
    _validate_required(df, schema)
    return df


def _validate_required(df: pd.DataFrame, schema: dict) -> None:
    missing = []
    for internal, spec in schema.get("columns", {}).items():
        if spec.get("required") and internal not in df.columns:
            missing.append(internal)
    if missing:
        raise ValueError(
            f"매핑 후 필수 컬럼 없음: {missing}. "
            "config/dataset_schema.json의 source 후보를 데이터셋 컬럼명에 맞게 수정하세요."
        )


def filter_data(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    schema = load_dataset_schema()
    min_len = get_min_skills_text_length(schema)
    stats = {"original": len(df)}

    df = df.dropna(subset=[SKILLS, JOB_TITLE, JOB_ID])
    df = df[df[SKILLS].astype(str).str.strip().ne("")]
    stats["after_null_drop"] = len(df)

    df = df.drop_duplicates(subset=[JOB_ID])
    stats["after_dedup"] = len(df)

    df = df[df[SKILLS].astype(str).str.len() >= min_len]
    stats["after_skill_length"] = len(df)

    logger.info(
        f"필터링 결과: {stats['original']} → {stats['after_skill_length']}건 "
        f"(NULL:{stats['original']-stats['after_null_drop']}, "
        f"중복:{stats['after_null_drop']-stats['after_dedup']}, "
        f"짧은스킬:{stats['after_dedup']-stats['after_skill_length']})"
    )
    return df.reset_index(drop=True), stats


def filter_non_it(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """카테고리 분류 후 Unknown(비IT) 공고 제거. categorizer 실행 후 호출."""
    if "category" not in df.columns:
        raise RuntimeError("filter_non_it 호출 전에 categorizer를 먼저 실행하세요.")

    before = len(df)
    it_df = df[df["category"] != "Unknown"].copy()
    removed = before - len(it_df)
    logger.info(f"비IT 공고 제거: {removed}건 제거 → {len(it_df)}건 남음")

    category_dist = it_df["category"].value_counts().to_dict()
    logger.info(f"카테고리 분포: {category_dist}")

    return it_df.reset_index(drop=True), {"removed_non_it": removed, "category_dist": category_dist}
