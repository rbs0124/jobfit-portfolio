"""
Phase 1 전체 파이프라인 실행 스크립트

실행:
  python run_phase1.py --data data/raw/jobs.xlsx
  python run_phase1.py --data c:/Users/rbs01/Desktop/neo4j_python/data.xlsx --sample

산출물 (data/processed/):
  - jobs_phase1.pkl          (정제된 DataFrame)
  - canonical_skills.json    (정규화 스킬 목록)
  - canonical_skill_map.pkl  (raw → canonical 매핑)
  - skill_embeddings.npy     (N_canonical × 384)
  - phase1_stats.json        (처리 통계)
"""

import argparse
import json
import logging
import os
import pickle
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase1")

from src.common.project_config import get_processed_dir, get_raw_data_path, get_skill_similarity_threshold
from src.phase1.loader import load_raw_data, filter_data, filter_non_it
from src.phase1.categorizer import categorize_jobs
from src.phase1.skill_extractor import extract_all_skills
from src.phase1.skill_normalizer import SkillNormalizer
from src.common.dataset_schema import JOB_TITLE


def run(data_path: str, sample: bool = False, no_gemini: bool = False) -> None:
    processed_dir = get_processed_dir()
    processed_dir.mkdir(parents=True, exist_ok=True)
    gemini_api_key = os.getenv("GEMINI_API_KEY") if not no_gemini else None
    all_stats = {}

    # ── Step 1: 로드 + 기본 필터링 ────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 1: 데이터 로드 및 필터링")
    df = load_raw_data(data_path)
    if sample:
        df = df.head(50)
        logger.info("샘플 모드: 상위 50건만 처리")

    df, stats = filter_data(df)
    all_stats["filtering"] = stats

    # ── Step 2: 카테고리 분류 ──────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 2: Job Title / Role → 카테고리 분류")
    df = categorize_jobs(df)

    df, it_stats = filter_non_it(df)
    all_stats["category"] = it_stats

    if len(df) == 0:
        logger.error("IT 공고가 0건입니다. category_rules.json 키워드를 확인하세요.")
        return

    # ── Step 3: 스킬 추출 ─────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 3: 스킬 추출 (Regex + Gemini fallback)")
    use_gemini = bool(gemini_api_key)
    if not use_gemini:
        logger.info("Gemini API 키 없음 → Regex only 모드")

    df, extract_stats = extract_all_skills(
        df,
        use_gemini_fallback=use_gemini,
        gemini_api_key=gemini_api_key,
    )
    all_stats["extraction"] = extract_stats

    # ── Step 4: 스킬 정규화 ───────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 4: 스킬 정규화 (Whitelist + SBERT cosine ≥ 0.85)")
    all_raw_skills = [skill for skill_list in df["skill_list"] for skill in skill_list]
    logger.info(f"전체 raw 스킬 토큰: {len(all_raw_skills)}개 (중복 포함)")

    threshold = get_skill_similarity_threshold()
    normalizer = SkillNormalizer(threshold=threshold)
    normalizer.build_canonical_set(all_raw_skills)
    normalizer.save(processed_dir)

    df["canonical_skills"] = df["skill_list"].apply(normalizer.normalize_skill_list)

    # canonical 스킬이 0개인 행 제거
    before = len(df)
    df = df[df["canonical_skills"].apply(len) > 0].reset_index(drop=True)
    all_stats["normalization"] = {
        "raw_unique": len(set(all_raw_skills)),
        "canonical_count": len(normalizer.canonical_skills),
        "removed_no_canonical": before - len(df),
    }

    # ── 저장 ──────────────────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("결과 저장 중...")

    with open(processed_dir / "jobs_phase1.pkl", "wb") as f:
        pickle.dump(df, f)

    with open(processed_dir / "phase1_stats.json", "w", encoding="utf-8") as f:
        json.dump(all_stats, f, ensure_ascii=False, indent=2)

    # ── 요약 출력 ──────────────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Phase 1 완료 요약")
    logger.info(f"  최종 IT 공고: {len(df)}건")
    logger.info(f"  카테고리 분포: {all_stats['category']['category_dist']}")
    logger.info(f"  canonical 스킬 수: {len(normalizer.canonical_skills)}개")
    logger.info(f"  산출물 위치: {processed_dir.resolve()}")
    logger.info("=" * 50)

    # 샘플 확인
    logger.info("샘플 확인 (첫 3건):")
    for _, row in df.head(3).iterrows():
        logger.info(
            f"  [{row['category']}] {row[JOB_TITLE]} | "
            f"canonical_skills: {row['canonical_skills'][:5]}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JobFit Phase 1 전처리")
    parser.add_argument(
        "--data",
        default=str(get_raw_data_path()),
        help="입력 데이터 파일 경로 (xlsx 또는 csv). 기본값: config/paths.json",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="상위 50건만 처리 (빠른 테스트용)",
    )
    parser.add_argument(
        "--no-gemini",
        action="store_true",
        help="Gemini fallback 비활성화 (Regex only)",
    )
    args = parser.parse_args()
    run(args.data, sample=args.sample, no_gemini=args.no_gemini)
