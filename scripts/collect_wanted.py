"""
원티드 채용공고 수집기 — 한국 실공고 풀 구축용.

기본 OFF. 수동 실행:
    python scripts/collect_wanted.py --categories backend frontend --per-category 200

데이터 수집 방침 (법적/윤리적):
  - rate limit 준수: 요청 사이 SLEEP_SEC 초 대기 (기본 2초)
  - 수집 규모는 학생 졸업작품 수준 (총 수천 건 이하)
  - User-Agent에 연락처 기재 — robots.txt 정신 존중
  - 비상업적·학술 목적 한정

원티드 API (브라우저 개발자도구에서 확인 가능한 공개 엔드포인트):
  목록: GET https://www.wanted.co.kr/api/v4/jobs?country=kr&tag_type_ids={CAT}&...
  상세: GET https://www.wanted.co.kr/api/v4/jobs/{job_id}

산출물: data/real_pool/wanted_{timestamp}.json
스키마는 src/api/real_pool.py 의 RealJob 와 호환.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("wanted_collector")

OUT_DIR = Path("data/real_pool")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# 카테고리 → tag_type_ids
# (원티드 카테고리 페이지 URL의 wdlist/{id}에 해당)
CATEGORIES = {
    "backend":    518,   # 개발 전체
    "frontend":   669,
    "android":    677,
    "ios":        678,
    "data":       655,
    "ml_ai":      1634,
    "devops":     660,
    "security":   665,
}

API_LIST   = "https://www.wanted.co.kr/api/v4/jobs"
API_DETAIL = "https://www.wanted.co.kr/api/v4/jobs/{job_id}"
HEADERS = {
    # 학술 수집 — 식별 가능한 User-Agent 권장
    "User-Agent": "JobFitGraduationProject/0.1 (academic; non-commercial)",
    "Accept": "application/json",
}
SLEEP_SEC = 2.0


def list_jobs(tag_id: int, limit: int = 20, offset: int = 0) -> list[dict]:
    params = {
        "country": "kr",
        "tag_type_ids": tag_id,
        "locations": "all",
        "years": -1,
        "currency": "KRW",
        "limit": limit,
        "offset": offset,
        "job_sort": "job.latest_order",
    }
    r = requests.get(API_LIST, params=params, headers=HEADERS, timeout=10)
    r.raise_for_status()
    return (r.json() or {}).get("data") or []


def fetch_detail(job_id: int) -> dict | None:
    try:
        r = requests.get(API_DETAIL.format(job_id=job_id), headers=HEADERS, timeout=10)
        r.raise_for_status()
        return (r.json() or {}).get("job")
    except Exception as e:
        logger.warning(f"상세 조회 실패 job_id={job_id}: {e}")
        return None


def to_real_job(detail: dict, source: str = "wanted") -> dict:
    """원티드 상세 응답 → RealPool 호환 dict."""
    skill_tags = detail.get("skill_tags") or []
    skills = [t.get("title", "") for t in skill_tags if t.get("title")]

    addr = detail.get("address") or {}
    company = (detail.get("company") or {}).get("name", "")

    detail_block = detail.get("detail") or {}
    desc_parts = [
        detail_block.get("intro", ""),
        detail_block.get("main_tasks", ""),
        detail_block.get("requirements", ""),
        detail_block.get("preferred_points", ""),
    ]
    description = "\n\n".join(p for p in desc_parts if p)

    return {
        "job_id": f"wanted_{detail.get('id')}",
        "title": detail.get("position", ""),
        "company": company,
        "source": source,
        "url": f"https://www.wanted.co.kr/wd/{detail.get('id')}",
        "skills": skills,
        "description": description,
        "location": addr.get("full_location") or addr.get("location") or "",
        "salary_range": "",  # 원티드는 보통 미공개
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def collect(categories: Iterable[str], per_category: int) -> list[dict]:
    out: list[dict] = []
    seen: set[int] = set()
    for cat in categories:
        if cat not in CATEGORIES:
            logger.warning(f"알 수 없는 카테고리: {cat} (가능: {list(CATEGORIES)})")
            continue
        tag_id = CATEGORIES[cat]
        logger.info(f"[{cat}] 수집 시작 (tag_id={tag_id}, 목표={per_category})")

        offset = 0
        kept_for_cat = 0
        while kept_for_cat < per_category:
            chunk = list_jobs(tag_id, limit=20, offset=offset)
            if not chunk:
                break
            for item in chunk:
                jid = item.get("id")
                if not jid or jid in seen:
                    continue
                seen.add(jid)
                detail = fetch_detail(jid)
                time.sleep(SLEEP_SEC)
                if not detail:
                    continue
                out.append(to_real_job(detail))
                kept_for_cat += 1
                if kept_for_cat >= per_category:
                    break
            offset += 20
            time.sleep(SLEEP_SEC)

        logger.info(f"[{cat}] 완료: {kept_for_cat}건")

    return out


def main():
    parser = argparse.ArgumentParser(description="원티드 채용공고 수집기 (학술용)")
    parser.add_argument(
        "--categories", nargs="+", default=["backend", "frontend", "data", "ml_ai"],
        help="대상 카테고리 (가능: " + ", ".join(CATEGORIES) + ")",
    )
    parser.add_argument("--per-category", type=int, default=200, help="카테고리당 수집 건수")
    parser.add_argument("--out", type=str, default="",
                        help="출력 파일명 (기본: wanted_{timestamp}.json)")
    args = parser.parse_args()

    jobs = collect(args.categories, args.per_category)

    fname = args.out or f"wanted_{datetime.now():%Y%m%d_%H%M}.json"
    out_path = OUT_DIR / fname
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(jobs, f, ensure_ascii=False, indent=2)

    logger.info(f"=== 수집 완료: {len(jobs)}건 → {out_path} ===")


if __name__ == "__main__":
    main()
