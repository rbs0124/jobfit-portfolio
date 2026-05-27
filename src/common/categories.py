"""
직군(category) 화이트리스트 — Cypher 동적 속성명 주입 방지.
"""

from fastapi import HTTPException

ALLOWED_JOB_CATEGORIES = frozenset({
    "ML/AI",
    "Backend",
    "Frontend",
    "DevOps",
    "Data",
    "Mobile",
    "Security",
})


def validate_job_category(category: str) -> str:
    cat = (category or "").strip()
    if cat not in ALLOWED_JOB_CATEGORIES:
        raise HTTPException(
            status_code=422,
            detail="지원하지 않는 직군입니다. "
            + ", ".join(sorted(ALLOWED_JOB_CATEGORIES)),
        )
    return cat


def category_freq_property(category: str) -> str:
    """Neo4j Skill 노드의 cf_* 속성명 (검증된 category만)."""
    cat = validate_job_category(category)
    return f"cf_{cat.replace('/', '_')}"
