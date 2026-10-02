"""
v0.2: 다중 데이터 소스 로더 (Kaggle + Naukri + Dice + LinkedIn ...)

config/sources.json 에 소스별 파일 경로·컬럼 매핑을 적고 enabled=true 로 켜면
run_phase1.py --sources 가 전부 읽어서 '같은 내부 스키마'로 맞춘 뒤 합친다.

내부 컬럼 (dataset_schema.py 와 동일): job_id, job_title, role, skills, company, ...
v0.2 추가 컬럼:
  source             : 데이터 출처 이름 (kaggle / naukri / dice / linkedin ...)
  preferred_skills   : 우대 스킬 원문 (Dice Optional Skills 등, 없으면 빈 문자열)

원칙
  - job_id 는 소스별 prefix 로 충돌 방지 (kaggle 은 기존 호환 위해 prefix 없음)
  - Role 컬럼이 없는 소스는 role_from_title=true → role = job_title (카테고리 분류용)
  - 스킬 정규화(SBERT)는 소스별로 하지 않고 run_phase1 에서 '합친 뒤 한 번만' 실행
    (소스별로 따로 하면 표준 스킬 목록이 서로 달라 병합 불가)
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd

from src.common.dataset_schema import (
    COMPANY, JOB_ID, JOB_TITLE, ROLE, SKILLS,
    apply_column_mapping, load_dataset_schema,
)
from src.common.project_config import PROJECT_ROOT

logger = logging.getLogger(__name__)

SOURCES_CONFIG = PROJECT_ROOT / "config" / "sources.json"
REQUIRED = [JOB_ID, JOB_TITLE, ROLE, SKILLS, COMPANY]


def load_sources_config(path: Path | None = None) -> dict:
    path = Path(path) if path else SOURCES_CONFIG
    if not path.exists():
        raise FileNotFoundError(f"sources 설정 없음: {path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read_table(path: Path) -> pd.DataFrame:
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"데이터 파일 없음: {path}")
    # 모든 컬럼을 문자열로 읽음: 숫자 ID 가 float 로 바뀌어 '010421006391' → '10421006391.0' 처럼
    # 앞자리 0 이 사라지거나 '1.0' 이 되는 문제 방지 (결측이 섞인 숫자 컬럼은 pandas 가 float 로 읽음)
    if path.suffix.lower() in (".xlsx", ".xls"):
        return pd.read_excel(path, dtype=str)
    if path.suffix.lower() == ".json":
        return pd.read_json(path, dtype=False).astype(object)
    if path.suffix.lower() == ".jsonl":
        return pd.read_json(path, lines=True, dtype=False).astype(object)
    for enc in ("utf-8", "utf-8-sig", "cp949", "euc-kr", "latin-1"):
        try:
            return pd.read_csv(path, encoding=enc, dtype=str, keep_default_na=True)
        except (UnicodeDecodeError, LookupError):
            continue
    raise ValueError(f"CSV 인코딩 감지 실패: {path}")


def _apply_source_mapping(df: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """spec['columns'] = {내부명: [원본 후보...]} 로 rename. 없으면 전역 dataset_schema 사용."""
    columns = spec.get("columns")
    if not columns:
        return apply_column_mapping(df, load_dataset_schema())
    rename = {}
    for internal, cands in columns.items():
        if cands is None:
            continue
        if isinstance(cands, str):
            cands = [cands]
        if internal in df.columns:
            continue
        found = next((c for c in cands if c in df.columns), None)
        if found:
            rename[found] = internal
    return df.rename(columns=rename)


def load_source(spec: dict) -> pd.DataFrame:
    """소스 1개 로드 → 내부 스키마 DataFrame."""
    name = spec["name"]
    paths = spec.get("paths") or [spec["path"]]
    frames = []
    for p in paths:
        raw = _read_table(Path(p))
        logger.info(f"[{name}] {p}: {len(raw)}건, 컬럼 {len(raw.columns)}개")
        frames.append(_apply_source_mapping(raw, spec))
    df = pd.concat(frames, ignore_index=True)

    for col, val in (spec.get("defaults") or {}).items():
        if col not in df.columns:
            df[col] = val
        else:
            df[col] = df[col].fillna(val)

    if spec.get("role_from_title") and ROLE not in df.columns and JOB_TITLE in df.columns:
        df[ROLE] = df[JOB_TITLE]
    if COMPANY not in df.columns:
        df[COMPANY] = ""
    if "preferred_skills" not in df.columns:
        df["preferred_skills"] = ""
    df["preferred_skills"] = df["preferred_skills"].fillna("").astype(str)

    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(
            f"[{name}] 매핑 후 필수 컬럼 없음: {missing}. 실제 컬럼: {list(df.columns)[:40]} — "
            "config/sources.json 의 columns 후보를 실제 컬럼명에 맞게 수정하세요 "
            "(python scripts/inspect_dataset.py <파일> 로 확인)."
        )

    before = len(df)
    df = df[df[JOB_ID].notna() & df[JOB_ID].astype(str).str.strip().ne("")].copy()
    if before != len(df):
        logger.info(f"[{name}] job_id 결측 {before - len(df)}건 제거")
    prefix = spec.get("id_prefix", "" if name == "kaggle" else f"{name}:")
    df[JOB_ID] = prefix + df[JOB_ID].astype(str).str.strip()
    df["source"] = name
    return df
