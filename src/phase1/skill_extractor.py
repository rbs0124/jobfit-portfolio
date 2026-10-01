"""
Phase 1 - Step 3: skills 컬럼 → 개별 스킬 리스트 추출
방식: Regex + 구분자 파싱 (Primary), Gemini JSON fallback (모호 케이스)

판단 기준 - Gemini fallback 트리거:
  - 쉼표/줄바꿈 구분자가 없고 길이가 60자 이상 (자연어 문장 가능성)
  - 추출된 스킬 후보가 1개 이하인 경우
"""

import re
import logging
import os
from typing import Optional

from src.common.dataset_schema import SKILLS

logger = logging.getLogger(__name__)

# 괄호 안 예시 "(e.g., React, Angular)" → "React, Angular" 추출
_PAREN_EXAMPLE_RE = re.compile(r"\(e\.?g\.?,?\s*([^)]+)\)")
# 불필요한 수식어 제거
_NOISE_RE = re.compile(
    r"\b(experience with|knowledge of|proficiency in|familiarity with"
    r"|understanding of|ability to|skills in|expertise in|background in"
    r"|exposure to|working knowledge of)\b",
    re.IGNORECASE,
)
# 최소 의미있는 스킬 길이
_MIN_SKILL_LEN = 2
_MAX_SKILL_LEN = 60


def _extract_paren_examples(text: str) -> tuple[str, list[str]]:
    """괄호 안 예시를 먼저 추출하고, 원문에서 괄호 제거."""
    extras: list[str] = []
    def _replace(m: re.Match) -> str:
        inner = m.group(1)
        parts = [p.strip() for p in re.split(r"[,/]", inner)]
        extras.extend(p for p in parts if p)
        return ""
    cleaned = _PAREN_EXAMPLE_RE.sub(_replace, text)
    return cleaned, extras


def _split_by_delimiters(text: str) -> list[str]:
    """쉼표, 줄바꿈, 슬래시, 불릿(·•) 기준 분리."""
    parts = re.split(r"[,\n\r/·•]+", text)
    return [p.strip() for p in parts if p.strip()]


def _clean_skill(raw: str) -> Optional[str]:
    """단일 스킬 후보 정제. None 반환 시 버림."""
    skill = _NOISE_RE.sub("", raw).strip()
    # 앞뒤 특수문자·괄호 제거
    skill = re.sub(r"^[\s\-–—:;()\[\]]+|[\s\-–—:;()\[\]]+$", "", skill)
    skill = re.sub(r"\s+", " ", skill)

    if len(skill) < _MIN_SKILL_LEN or len(skill) > _MAX_SKILL_LEN:
        return None
    # 알파벳 없는 경우 제거
    if not re.search(r"[a-zA-Z]", skill):
        return None
    # 단어 수 > 4인 경우 자연어 문장으로 판단 → 버림
    # 단, C++, Node.js처럼 특수문자 포함된 기술명은 단어 1~2개여서 해당 없음
    word_count = len(skill.split())
    if word_count > 4:
        return None
    return skill


def _is_ambiguous(raw_text: str, extracted: list[str]) -> bool:
    """Gemini fallback 여부 판단."""
    has_delimiter = bool(re.search(r"[,\n\r]", raw_text))
    is_long = len(raw_text) > 60
    too_few = len(extracted) <= 1
    return (not has_delimiter and is_long) or too_few


def extract_with_regex(raw_text: str) -> list[str]:
    """Regex 기반 스킬 추출."""
    text, extras = _extract_paren_examples(raw_text)
    parts = _split_by_delimiters(text)
    candidates = parts + extras

    skills = []
    for c in candidates:
        cleaned = _clean_skill(c)
        if cleaned and cleaned not in skills:
            skills.append(cleaned)
    return skills


def extract_with_gemini(
    raw_text: str, api_key: str, max_retries: int = 3, backoff_base: float = 2.0
) -> list[str]:
    """Gemini JSON fallback — 모호한 자연어 스킬 텍스트 처리.

    503(UNAVAILABLE)/일시적 네트워크 오류 대비 지수 백오프 재시도 포함.
    """
    import time

    try:
        from google import genai
        client = genai.Client(api_key=api_key)

        prompt = (
            "다음 텍스트에서 기술 스킬 이름만 JSON 배열로 추출하세요. "
            "자연어 설명은 제거하고 스킬명만 반환하세요. "
            "반드시 JSON 배열 형식만 반환하세요. 예: [\"Python\", \"Docker\"]\n\n"
            f"텍스트: {raw_text}"
        )

        response = None
        last_err = None
        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model="gemini-3.8-flash", contents=prompt
                )
                last_err = None
                break
            except Exception as retry_err:
                last_err = retry_err
                msg = str(retry_err)
                # 503(UNAVAILABLE)/일시적 연결 끊김만 재시도, 그 외(404 등)는 즉시 포기
                if "UNAVAILABLE" in msg or "10054" in msg or "503" in msg:
                    if attempt < max_retries - 1:
                        time.sleep(backoff_base * (2 ** attempt))
                        continue
                raise
        if last_err is not None:
            raise last_err

        text = response.text.strip()

        # JSON 배열 파싱
        import json
        match = re.search(r"\[.*?\]", text, re.DOTALL)
        if match:
            skills = json.loads(match.group())
            return [s.strip() for s in skills if isinstance(s, str) and s.strip()]
    except Exception as e:
        logger.warning(f"Gemini fallback 실패: {e}")
    return []


def extract_skills(
    raw_text: str,
    use_gemini_fallback: bool = True,
    gemini_api_key: Optional[str] = None,
) -> dict:
    """
    단일 skills 텍스트에서 스킬 리스트 추출.
    Returns: {"skills": [...], "method": "regex" | "gemini" | "regex+gemini"}
    """
    regex_skills = extract_with_regex(raw_text)

    if _is_ambiguous(raw_text, regex_skills) and use_gemini_fallback and gemini_api_key:
        gemini_skills = extract_with_gemini(raw_text, gemini_api_key)
        if gemini_skills:
            # Regex 결과 + Gemini 결과 합집합 (중복 제거)
            merged = list(dict.fromkeys(regex_skills + gemini_skills))
            return {"skills": merged, "method": "regex+gemini"}
        return {"skills": regex_skills, "method": "regex"}

    return {"skills": regex_skills, "method": "regex"}


def extract_all_skills(
    df,
    use_gemini_fallback: bool = True,
    gemini_api_key: Optional[str] = None,
) -> tuple:
    """
    DataFrame 전체 skills 컬럼 처리.
    Returns: (df_with_skill_list, stats)
    """
    import pandas as pd

    results = []
    methods = {"regex": 0, "gemini": 0, "regex+gemini": 0}

    for raw in df[SKILLS]:
        result = extract_skills(
            str(raw),
            use_gemini_fallback=use_gemini_fallback,
            gemini_api_key=gemini_api_key,
        )
        results.append(result["skills"])
        methods[result["method"]] = methods.get(result["method"], 0) + 1

    df = df.copy()
    df["skill_list"] = results

    # 스킬이 하나도 추출 안 된 행 제거
    before = len(df)
    df = df[df["skill_list"].apply(len) > 0].reset_index(drop=True)
    removed = before - len(df)

    stats = {
        "extraction_methods": methods,
        "removed_empty_skills": removed,
        "total_remaining": len(df),
    }
    logger.info(f"스킬 추출 완료: {stats}")
    return df, stats
