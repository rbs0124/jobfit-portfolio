"""
APScheduler 일 1회 pytrends 배치
- 상위 50개 스킬 검색 트렌드 캐싱
- momentum_score = 전월 대비 delta 계산 → Skill 노드 갱신
- Rate Limit / 차단 시 기존 캐시 유지 (stale fallback)
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

# 하드코딩 금지 — PROJECT_ROOT 기반
from src.common.project_config import get_processed_dir
CACHE_PATH = get_processed_dir() / "trends_cache.json"
TOP_N = int(os.getenv("PYTRENDS_TOP_N", "50"))
# D11: 한국 스킬명도 영문 표기(Python, React)가 일반적이지만, 한글 스킬이 섞이면 hl 영향.
# 환경변수로 노출하여 운영자가 결정 가능. 기본은 en-US (스킬명 영문 기준).
PYTRENDS_HL = os.getenv("PYTRENDS_HL", "en-US")
PYTRENDS_GEO = os.getenv("PYTRENDS_GEO", "")  # "KR" 권장 시 환경변수로


def _load_cache() -> dict:
    if CACHE_PATH.exists():
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_cache(data: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def fetch_trends(skills: list[str]) -> dict[str, float]:
    """pytrends로 스킬 검색량 조회. 실패 시 빈 dict 반환."""
    try:
        from pytrends.request import TrendReq
        pt = TrendReq(hl=PYTRENDS_HL, tz=0, timeout=(10, 25))
        results: dict[str, float] = {}

        # pytrends는 한 번에 최대 5개
        for i in range(0, min(len(skills), TOP_N), 5):
            batch = skills[i:i+5]
            try:
                kwargs = {"timeframe": "today 1-m"}
                if PYTRENDS_GEO:
                    kwargs["geo"] = PYTRENDS_GEO
                pt.build_payload(batch, **kwargs)
                df = pt.interest_over_time()
                if df.empty:
                    continue
                for skill in batch:
                    if skill in df.columns:
                        results[skill] = float(df[skill].mean())
            except Exception as e:
                logger.warning(f"pytrends 배치 실패 ({batch}): {e}")
                continue

        return results
    except Exception as e:
        logger.warning(f"pytrends 전체 실패: {e}")
        return {}


def run_trends_batch(driver) -> None:
    """
    배치 실행 진입점 (APScheduler에서 호출).
    E18: driver가 끊겼을 때 재연결 시도.
    1. Neo4j에서 상위 스킬 조회
    2. pytrends 검색량 조회
    3. momentum_score 계산 후 Skill 노드 갱신
    4. 캐시 저장
    """
    logger.info("pytrends 배치 시작")
    cache = _load_cache()
    prev_scores: dict[str, float] = cache.get("scores", {})

    # E18: driver 재연결 — 세션 오픈 실패 시 재연결 후 재시도
    def _get_session():
        try:
            return driver.session()
        except Exception as e:
            logger.warning(f"Neo4j 세션 오픈 실패, 재연결 시도: {e}")
            try:
                driver.verify_connectivity()
                return driver.session()
            except Exception as e2:
                logger.error(f"Neo4j 재연결 실패: {e2}")
                raise

    # Neo4j에서 importance_score 상위 TOP_N 스킬 조회
    try:
        with _get_session() as session:
            results = session.run(
                "MATCH (s:Skill) RETURN s.name AS name ORDER BY s.importance_score DESC LIMIT $n",
                n=TOP_N,
            )
            top_skills = [r["name"] for r in results]
    except Exception as e:
        logger.error(f"Neo4j 스킬 조회 실패 — 배치 스킵: {e}")
        return

    if not top_skills:
        logger.warning("스킬 없음 — 배치 스킵")
        return

    # 검색량 조회
    current_scores = fetch_trends(top_skills)

    if not current_scores:
        logger.warning("pytrends 응답 없음 — stale 캐시 유지")
        return

    # momentum_score = (현재 - 이전) / (이전 + 1)
    momentum: dict[str, float] = {}
    for skill, score in current_scores.items():
        prev = prev_scores.get(skill, score)
        momentum[skill] = (score - prev) / (prev + 1)

    # Neo4j 갱신 — E18: 실패해도 캐시는 저장 (다음 배치에 delta 계산 가능)
    records = [{"name": s, "momentum": m} for s, m in momentum.items()]
    try:
        with _get_session() as session:
            session.run(
                """
                UNWIND $records AS r
                MATCH (s:Skill {name: r.name})
                SET s.momentum_score = r.momentum
                """,
                records=records,
            )
    except Exception as e:
        logger.error(f"momentum_score Neo4j 갱신 실패 (캐시는 저장됨): {e}")

    # 캐시 저장
    _save_cache({
        "scores": current_scores,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "skill_count": len(current_scores),
    })

    logger.info(f"pytrends 배치 완료: {len(momentum)}개 스킬 momentum_score 갱신")
