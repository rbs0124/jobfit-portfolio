"""
Phase 1 전체 파이프라인 실행 스크립트

실행:
  python run_phase1.py --data data/raw/job_descriptions.csv --no-gemini      # 단일 파일 (기존 방식)
  python run_phase1.py --sources --no-gemini                                  # v0.2: config/sources.json 의 enabled 소스 전부 병합
  python run_phase1.py --sources --template-cap 50                            # 템플릿 복제 상한 지정
  python run_phase1.py --data ... --template-cap 100                          # 단일 파일에도 상한 적용 가능 (기본: 끔)
  python run_phase1.py --sources --no-gemini --min-skill-df 5 --skill-stoplist config/skill_stoplist.json   # (실험) 스킬 사전 정제

산출물 (data/processed/):
  - jobs_phase1.pkl          (정제된 DataFrame — v0.2: source, canonical_preferred_skills 컬럼 추가)
  - canonical_skills.json    (정규화 스킬 목록)
  - canonical_skill_map.pkl  (raw → canonical 매핑)
  - skill_embeddings.npy     (N_canonical × 384)
  - phase1_stats.json        (처리 통계 — v0.2: 소스별 통계, 템플릿 상한 전후 수)

v0.2 원칙
  - 스킬 정규화(SBERT 클러스터링)는 '모든 소스를 합친 뒤 딱 한 번' 실행 → 소스 간 표준 스킬 목록 일치
  - 정규화 순서는 빈도 기반으로 결정적 (skill_normalizer v0.2)
  - 템플릿 상한(template_cap): (소스, 카테고리, 직무명 템플릿, 표준 스킬셋) 이 같은 공고는 최대 N건
"""

import argparse
import html
import json
import logging
import os
import pickle
import re

import pandas as pd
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
from src.phase1.skill_extractor import extract_all_skills, extract_with_regex
from src.phase1.skill_normalizer import SkillNormalizer
from src.common.dataset_schema import JOB_DESCRIPTION, JOB_ID, JOB_TITLE


def _prepare_one(df: pd.DataFrame, name: str, gemini_api_key, sample: bool) -> tuple[pd.DataFrame, dict]:
    """한 소스: 필터 → 카테고리 → 스킬 추출(필수/우대). 정규화는 아직 안 함."""
    stats: dict = {}
    if sample:
        df = df.head(50)
    df, stats["filtering"] = filter_data(df)
    df = categorize_jobs(df)
    df, stats["category"] = filter_non_it(df)
    if len(df) == 0:
        logger.warning(f"[{name}] IT 공고 0건 — category_rules.json 확인")
        return df, stats
    df, stats["extraction"] = extract_all_skills(
        df, use_gemini_fallback=bool(gemini_api_key), gemini_api_key=gemini_api_key,
    )
    # 우대 스킬은 구조화된 목록(쉼표 구분)이 대부분 → regex 만 사용, 행 제거 없음
    if "preferred_skills" in df.columns:
        df["preferred_skill_list"] = [
            extract_with_regex(str(t)) if str(t).strip() else [] for t in df["preferred_skills"]
        ]
    else:
        df["preferred_skill_list"] = [[] for _ in range(len(df))]
    stats["rows_after_extraction"] = len(df)
    return df, stats


_TAG_RE = re.compile(r"<[^>]+>")


def strip_html(text):
    """2026-10-06: Naukri 설명의 52.7% 에 <br> 등이 섞여 Phase4 TF-IDF 어휘(500개)에 br/li/ul/div/strong/span 이
    들어가던 문제. 태그 → 공백, 엔티티(&nbsp; 등) 해제, 공백 정리. 결측은 그대로."""
    if not isinstance(text, str):
        return text
    return " ".join(html.unescape(_TAG_RE.sub(" ", text)).split())


def _title_key(title: str) -> str:
    from src.phase4.splitter import _title_template_key
    return _title_template_key(str(title))


def apply_template_cap(df: pd.DataFrame, cap: int | None, seed: int = 42) -> tuple[pd.DataFrame, dict]:
    """(source, category, 직무명 템플릿, 표준 스킬셋) 그룹당 최대 cap 건. 결정적 샘플링."""
    if not cap:
        return df, {"enabled": False}
    key = (
        df["source"].astype(str) + "||" + df["category"].astype(str) + "||"
        + df[JOB_TITLE].map(_title_key) + "||"
        + df["canonical_skills"].map(lambda xs: "|".join(sorted(xs)))
    )
    before = len(df)
    shuffled = df.assign(_k=key).sample(frac=1.0, random_state=seed)
    kept = shuffled.groupby("_k", sort=False).head(cap).sort_index().drop(columns="_k")
    by_source = {
        s: {"before": int((df["source"] == s).sum()), "after": int((kept["source"] == s).sum())}
        for s in sorted(df["source"].unique())
    }
    stats = {
        "enabled": True, "cap": cap, "before": before, "after": len(kept),
        "n_templates": int(key.nunique()), "by_source": by_source,
    }
    logger.info(f"템플릿 상한 cap={cap}: {before} → {len(kept)}건 (템플릿 {stats['n_templates']}개) {by_source}")
    return kept.reset_index(drop=True), stats


def prune_skill_vocab(df: pd.DataFrame, normalizer: SkillNormalizer, min_df: int | None,
                      stoplist_path: str | None) -> dict:
    """(실험, 기본 꺼짐) 등장 공고 수 < min_df 인 표준 스킬과 불용어 스킬을 사전·임베딩·공고에서 함께 제거.

    canonical_skills.json 의 i번째 == skill_embeddings.npy 의 i번째 행 (C15) 을 유지하도록 같이 자른다.
    """
    if not min_df and not stoplist_path:
        return {"enabled": False}
    from collections import Counter
    stop: set[str] = set()
    if stoplist_path:
        with open(stoplist_path, encoding="utf-8") as f:
            stop = {s.lower() for s in json.load(f)["stoplist"]}
    counts = Counter(s for lst in df["canonical_skills"] for s in lst)
    keep = {s for s in normalizer.canonical_skills
            if counts.get(s, 0) >= (min_df or 0) and s.lower() not in stop}
    idx = [i for i, s in enumerate(normalizer.canonical_skills) if s in keep]
    before = len(normalizer.canonical_skills)
    normalizer.canonical_skills = [normalizer.canonical_skills[i] for i in idx]
    normalizer.canonical_embeddings = normalizer.canonical_embeddings[idx]
    normalizer.skill_map = {raw: c for raw, c in normalizer.skill_map.items() if c in keep}
    df["canonical_skills"] = [[s for s in lst if s in keep] for lst in df["canonical_skills"]]
    df["canonical_preferred_skills"] = [[s for s in lst if s in keep] for lst in df["canonical_preferred_skills"]]
    stats = {
        "enabled": True, "min_df": min_df, "stoplist": stoplist_path, "stoplist_size": len(stop),
        "canonical_before": before, "canonical_after": len(idx),
        "removed_by_stoplist": sum(1 for s in counts if s.lower() in stop),
    }
    logger.info(f"스킬 사전 정제: {stats}")
    return stats


def run(
    data_path: str | None = None,
    sample: bool = False,
    no_gemini: bool = False,
    use_sources: bool = False,
    sources_path: str | None = None,
    template_cap: int | None = None,
    min_skill_df: int | None = None,
    skill_stoplist: str | None = None,
) -> None:
    processed_dir = get_processed_dir()
    processed_dir.mkdir(parents=True, exist_ok=True)
    gemini_api_key = os.getenv("GEMINI_API_KEY") if not no_gemini else None
    if not gemini_api_key:
        logger.info("Gemini 비활성 → Regex only 모드")
    all_stats: dict = {"sources": {}}

    # ── Step 1~3: 소스별 로드/필터/분류/추출 ────────────────────────────────
    frames = []
    if use_sources:
        from src.phase1.sources import load_sources_config, load_source
        cfg = load_sources_config(sources_path)
        enabled = [s for s in cfg["sources"] if s.get("enabled")]
        if not enabled:
            raise SystemExit("config/sources.json 에 enabled=true 소스가 없음")
        if template_cap is None:
            template_cap = cfg.get("template_cap")
        for spec in enabled:
            logger.info("=" * 50)
            logger.info(f"소스 [{spec['name']}] 처리")
            df_src = load_source(spec)
            df_src, st = _prepare_one(df_src, spec["name"], gemini_api_key, sample)
            all_stats["sources"][spec["name"]] = st
            if len(df_src):
                frames.append(df_src)
    else:
        logger.info("=" * 50)
        logger.info(f"단일 파일 모드: {data_path}")
        df_src = load_raw_data(data_path)
        df_src["source"] = "kaggle"
        if "preferred_skills" not in df_src.columns:
            df_src["preferred_skills"] = ""
        df_src, st = _prepare_one(df_src, "kaggle", gemini_api_key, sample)
        all_stats["sources"]["kaggle"] = st
        if len(df_src):
            frames.append(df_src)

    if not frames:
        logger.error("처리할 공고가 없습니다.")
        return
    df = pd.concat(frames, ignore_index=True)
    if JOB_DESCRIPTION in df.columns:
        df[JOB_DESCRIPTION] = df[JOB_DESCRIPTION].map(strip_html)
    dup = df.duplicated(subset=[JOB_ID]).sum()
    if dup:
        logger.warning(f"소스 간 job_id 중복 {dup}건 제거 (id_prefix 확인)")
        df = df.drop_duplicates(subset=[JOB_ID]).reset_index(drop=True)

    # ── Step 4: 스킬 정규화 — 병합 corpus 에서 1회 ───────────────────────────
    logger.info("=" * 50)
    logger.info("Step 4: 스킬 정규화 (전체 소스 합쳐서 1회, Whitelist + SBERT cosine)")
    all_raw_skills = [s for lst in df["skill_list"] for s in lst] + \
                     [s for lst in df["preferred_skill_list"] for s in lst]
    logger.info(f"전체 raw 스킬 토큰: {len(all_raw_skills)}개 (중복 포함)")

    normalizer = SkillNormalizer(threshold=get_skill_similarity_threshold())
    normalizer.build_canonical_set(all_raw_skills)

    df["canonical_skills"] = df["skill_list"].apply(normalizer.normalize_skill_list)
    df["canonical_preferred_skills"] = [
        [s for s in normalizer.normalize_skill_list(pref) if s not in set(req)]
        for pref, req in zip(df["preferred_skill_list"], df["canonical_skills"])
    ]
    all_stats["skill_prune"] = prune_skill_vocab(df, normalizer, min_skill_df, skill_stoplist)
    normalizer.save(processed_dir)

    before = len(df)
    df = df[df["canonical_skills"].apply(len) > 0].reset_index(drop=True)
    all_stats["normalization"] = {
        "raw_unique": len(set(all_raw_skills)),
        "canonical_count": len(normalizer.canonical_skills),
        "removed_no_canonical": before - len(df),
    }

    # ── Step 5: 템플릿 상한 ────────────────────────────────────────────────
    df, all_stats["template_cap"] = apply_template_cap(df, template_cap)

    # ── 저장 ──────────────────────────────────────────────────────────────
    all_stats["final"] = {
        "rows": len(df),
        "by_source": df["source"].value_counts().to_dict(),
        "category_dist": df["category"].value_counts().to_dict(),
        "rows_with_preferred": int((df["canonical_preferred_skills"].apply(len) > 0).sum()),
    }
    with open(processed_dir / "jobs_phase1.pkl", "wb") as f:
        pickle.dump(df, f)
    with open(processed_dir / "phase1_stats.json", "w", encoding="utf-8") as f:
        json.dump(all_stats, f, ensure_ascii=False, indent=2, default=str)

    logger.info("=" * 50)
    logger.info("Phase 1 완료 요약")
    logger.info(f"  최종 공고: {len(df)}건 / 소스별: {all_stats['final']['by_source']}")
    logger.info(f"  카테고리 분포: {all_stats['final']['category_dist']}")
    logger.info(f"  canonical 스킬 수: {len(normalizer.canonical_skills)}개")
    logger.info(f"  우대 스킬 보유 공고: {all_stats['final']['rows_with_preferred']}건")
    logger.info(f"  산출물 위치: {processed_dir.resolve()}")
    for _, row in df.head(3).iterrows():
        logger.info(f"  [{row['source']}/{row['category']}] {row[JOB_TITLE]} | {row['canonical_skills'][:5]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JobFit Phase 1 전처리")
    parser.add_argument("--data", default=str(get_raw_data_path()),
                        help="단일 입력 파일 (xlsx/csv). 기본값: config/paths.json")
    parser.add_argument("--sources", action="store_true",
                        help="config/sources.json 의 enabled 소스를 모두 읽어 병합 (v0.2)")
    parser.add_argument("--sources-config", default=None, help="sources.json 경로 (기본 config/sources.json)")
    parser.add_argument("--template-cap", type=int, default=None,
                        help="(소스,카테고리,직무명,스킬셋) 동일 공고 최대 건수. --sources 모드 기본값은 sources.json")
    parser.add_argument("--sample", action="store_true", help="소스별 상위 50건만 (빠른 테스트)")
    parser.add_argument("--no-gemini", action="store_true", help="Gemini fallback 비활성화")
    parser.add_argument("--min-skill-df", type=int, default=None,
                        help="(실험) 등장 공고 수가 이보다 적은 표준 스킬 제거. 기본: 끔")
    parser.add_argument("--skill-stoplist", default=None,
                        help="(실험) 불용어 스킬 목록 JSON (예: config/skill_stoplist.json). 기본: 끔")
    args = parser.parse_args()
    run(
        data_path=args.data, sample=args.sample, no_gemini=args.no_gemini,
        use_sources=args.sources, sources_path=args.sources_config, template_cap=args.template_cap,
        min_skill_df=args.min_skill_df, skill_stoplist=args.skill_stoplist,
    )
