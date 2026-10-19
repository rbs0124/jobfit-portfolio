"""Gemini 공용 호출 — 무료 등급 한도(gemini-3.8-flash: RPM 5, RPD 20) 대응.

- 호출 간 최소 간격 GEMINI_MIN_INTERVAL 초 (기본 13 → 분당 5회 미만)
- 429 분당 한도: 응답의 retryDelay 만큼 기다린 뒤 재시도
- 429 일일 한도(PerDay): DailyQuotaExceeded 발생 → 호출부가 즉시 중단
- 503/연결 끊김: 지수 백오프 재시도
- 성공 응답은 (모델, 프롬프트) 해시로 data/cache/gemini_cache.json 에 저장
  → 같은 실행을 다음 날 다시 돌리면 이미 받은 부분은 호출 없이 이어서 진행
실패는 None 반환 (빈 결과 [] 와 구분).
"""

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CACHE_PATH = Path("data/cache/gemini_cache.json")
_last_call = 0.0
_cache: Optional[dict] = None
_client = None


class DailyQuotaExceeded(RuntimeError):
    pass


def model_name() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-3.8-flash")


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        _cache = json.loads(CACHE_PATH.read_text(encoding="utf-8")) if CACHE_PATH.exists() else {}
    return _cache


def _save_cache() -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CACHE_PATH)


def _throttle() -> None:
    global _last_call
    wait = float(os.getenv("GEMINI_MIN_INTERVAL", "13")) - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def generate(prompt: str, api_key: str, max_retries: int = 4) -> Optional[str]:
    """프롬프트 1회 호출 → 응답 텍스트. 실패 시 None, 일일 한도 소진 시 DailyQuotaExceeded."""
    key = hashlib.sha256(f"{model_name()}\n{prompt}".encode("utf-8")).hexdigest()
    cache = _load_cache()
    if key in cache:
        return cache[key]

    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=api_key)

    for attempt in range(max_retries):
        _throttle()
        try:
            text = _client.models.generate_content(model=model_name(), contents=prompt).text
        except Exception as e:
            msg = str(e)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                if "PerDay" in msg:
                    raise DailyQuotaExceeded(msg[:300]) from e
                m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", msg)
                delay = float(m.group(1)) + 1 if m else 60.0
            elif "UNAVAILABLE" in msg or "503" in msg or "10054" in msg:
                delay = 5.0 * 2 ** attempt
            else:
                logger.warning(f"Gemini 호출 실패(재시도 안 함): {msg[:300]}")
                return None
            logger.warning(f"Gemini 일시 실패 ({attempt + 1}/{max_retries}), {delay:.0f}초 후 재시도: {msg[:120]}")
            time.sleep(delay)
            continue
        if text:
            cache[key] = text
            _save_cache()
        return text
    logger.warning("Gemini 재시도 소진")
    return None


def parse_json(text: Optional[str]):
    """응답에서 첫 JSON 배열/객체 파싱 (```json 펜스 허용). 실패 시 None."""
    if not text:
        return None
    m = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group())
    except json.JSONDecodeError:
        return None
