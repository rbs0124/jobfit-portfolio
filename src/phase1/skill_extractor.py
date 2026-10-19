"""
Phase 1 - Step 3: skills 컬럼 → 개별 스킬 리스트 추출
방식: Regex + 구분자 파싱 (Primary), Gemini JSON fallback (모호 케이스, 묶음 호출)

판단 기준 - Gemini fallback 트리거:
  - 쉼표/줄바꿈 구분자가 없고 길이가 60자 이상 (자연어 문장 가능성)
  - 추출된 스킬 후보가 1개 이하인 경우
"""

import json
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


BATCH_PROMPT = (
    "아래 JSON 객체의 각 값은 채용공고의 스킬 텍스트입니다. 각 텍스트에서 기술 스킬 이름만 뽑으세요. "
    "자연어 설명은 버리고 스킬명만 남깁니다.\n"
    "같은 키를 쓰는 JSON 객체 하나만 반환하세요. 예: {{\"0\": [\"Python\", \"Docker\"], \"1\": []}}\n\n"
    "{payload}"
)


def extract_batch_with_gemini(texts: list[str], api_key: str) -> list[Optional[list[str]]]:
    """여러 스킬 텍스트를 한 번의 호출로 처리. 텍스트별 결과, 실패한 항목은 None.
    일일 한도 소진 시 DailyQuotaExceeded 를 그대로 올림 (호출부가 중단)."""
    from src.common.gemini_client import generate, parse_json

    payload = json.dumps({str(i): t for i, t in enumerate(texts)}, ensure_ascii=False)
    out = parse_json(generate(BATCH_PROMPT.format(payload=payload), api_key))
    if not isinstance(out, dict):
        return [None] * len(texts)
    res: list[Optional[list[str]]] = []
    for i in range(len(texts)):
        v = out.get(str(i))
        res.append([s.strip() for s in v if isinstance(s, str) and s.strip()] if isinstance(v, list) else None)
    return res


def extract_with_gemini(raw_text: str, api_key: str) -> list[str]:
    """단건 호환용 (test_gemini_recovery.py). 실패 시 []."""
    return extract_batch_with_gemini([raw_text], api_key)[0] or []


def extract_all_skills(
    df,
    use_gemini_fallback: bool = True,
    gemini_api_key: Optional[str] = None,
) -> tuple:
    """
    DataFrame 전체 skills 컬럼 처리. 모호한 행만 GEMINI_BATCH(기본 50)개씩 묶어 Gemini 호출.
    일일 한도에 걸리면 남은 행은 regex 결과로 두고 진행 (캐시 덕에 재실행 시 이어서 처리).
    Returns: (df_with_skill_list, stats)
    """
    raws = [str(r) for r in df[SKILLS]]
    results = [extract_with_regex(r) for r in raws]
    methods = {"regex": len(raws), "regex+gemini": 0, "gemini_failed": 0, "gemini_pending": 0}

    if use_gemini_fallback and gemini_api_key:
        from src.common.gemini_client import DailyQuotaExceeded

        amb: dict[str, list[int]] = {}
        for i, (r, sk) in enumerate(zip(raws, results)):
            if _is_ambiguous(r, sk):
                amb.setdefault(r, []).append(i)
        texts = list(amb)
        size = int(os.getenv("GEMINI_BATCH", "50"))
        logger.info(f"Gemini 대상: 모호한 텍스트 {len(texts)}개 → {-(-len(texts) // size)}회 호출")
        done = 0
        try:
            for b in range(0, len(texts), size):
                chunk = texts[b:b + size]
                for t, g in zip(chunk, extract_batch_with_gemini(chunk, gemini_api_key)):
                    if g is None:
                        methods["gemini_failed"] += 1
                    elif g:
                        for i in amb[t]:
                            results[i] = list(dict.fromkeys(results[i] + g))
                            methods["regex"] -= 1
                            methods["regex+gemini"] += 1
                done = b + len(chunk)
                logger.info(f"  Gemini {done}/{len(texts)}")
        except DailyQuotaExceeded as e:
            methods["gemini_pending"] = len(texts) - done
            logger.warning(f"Gemini 일일 한도 소진 → 남은 {len(texts) - done}개는 regex 만 사용. 내일 재실행하면 이어서 처리. ({e})")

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
