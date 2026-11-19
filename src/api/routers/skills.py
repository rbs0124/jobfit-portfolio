"""
스킬 관련 라우터
- GET  /skills/normalize  : 스킬 정규화 엔드포인트
- GET/POST/DELETE /skills/presets : 내 스킬 프리셋
- POST /skills/user        : 유저 스킬 추가 (user_emb 즉시 재계산)
- DELETE /skills/user/{skill} : 유저 스킬 삭제 (user_emb 즉시 재계산)
"""

import json
import logging
from typing import Annotated

import numpy as np
import torch
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from src.api.deps import (
    get_current_user,
    get_model_store,
    get_pg_session,
    get_skill_normalizer as get_normalizer,
    reload_skill_normalizer,
    ModelStore,
    neo4j_session,
)
from src.api.models.user import UserSkillPresetORM, SkillPresetCreate, SkillPresetOut
from src.phase1.skill_normalizer import SkillNormalizer

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/skills", tags=["skills"])

_MAX_PRESETS_PER_USER = 30
# L2: 라우터별 _normalizer 제거 — deps.py의 단일 캐시 사용


def _recompute_user_emb(user_id: str, neo4j, store: ModelStore) -> None:
    """스킬 변경 후 user_emb 즉시 재계산 → User 노드 갱신"""
    result = neo4j.run(
        """
        MATCH (u:User {user_id: $uid})-[:HAS_SKILL]->(s:Skill)
        RETURN s.name AS name
        """,
        uid=user_id,
    )
    skill_names = [r["name"] for r in result]

    if not skill_names or store.skill_embeddings is None:
        return

    # A2-5 수정: inline mean → 단일 헬퍼 통일
    user_emb_np = store.encode_user_via_gnn(skill_names)
    if user_emb_np is None:
        return

    neo4j.run(
        "MATCH (u:User {user_id: $uid}) SET u.embedding = $emb",
        uid=user_id, emb=user_emb_np.tolist(),
    )


def _preset_to_out(row: UserSkillPresetORM) -> SkillPresetOut:
    try:
        skills = json.loads(row.skills) if row.skills else []
    except json.JSONDecodeError:
        skills = []
    if not isinstance(skills, list):
        skills = []
    return SkillPresetOut(
        preset_id=row.preset_id,
        name=row.name,
        skills=[str(s) for s in skills],
        created_at=row.created_at.isoformat() if row.created_at else None,
    )


# ── 엔드포인트 ───────────────────────────────────────────────────────────────

class NormalizeRequest(BaseModel):
    skills: list[str]


class SkillAddRequest(BaseModel):
    skill: str


@router.post("/reload-normalizer")
def reload_normalizer():
    """
    D14 + L2: SkillNormalizer 강제 재로드.
    deps.py의 단일 캐시를 비우므로 7개 라우터 모두 즉시 새 alias 적용.
    """
    try:
        n = reload_skill_normalizer()
        return {"reloaded": True, "canonical_count": len(n.canonical_skills)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"SkillNormalizer 재로드 실패: {e}")


_KR_SKILL_FREQ: dict[str, int] = {}   # 국내 공고에 붙은 스킬 → 공고 수 (첫 요청 때 1회, 재시작 전까지 고정)


def _kr_skill_freq(neo4j) -> dict[str, int]:
    if not _KR_SKILL_FREQ:
        from src.api.routers.jobs import SERVICE_JOB_SOURCE
        rows = neo4j.run(
            "MATCH (j:Job {source: $src})-[:REQUIRES|PREFERS]->(s:Skill) RETURN s.name AS name, count(DISTINCT j) AS n",
            src=SERVICE_JOB_SOURCE,
        )
        _KR_SKILL_FREQ.update({r["name"]: r["n"] for r in rows})
    return _KR_SKILL_FREQ


@router.get("/suggest")
def suggest_skills(q: str = "", top_n: int = 6, neo4j=Depends(neo4j_session)):
    """자동완성: 입력 쿼리와 유사한 canonical 스킬 제안.
    2026-11-19: 국내 공고에 실제 붙는 스킬을 앞으로 (추천 대상이 국내 공고뿐이라 그 이름으로 넣어야 결과가 맞음).
    입력과 정확히 일치한 스킬은 맨 앞 유지."""
    if not q or len(q) < 1:
        return {"suggestions": []}
    normalizer = get_normalizer()
    exact = normalizer._normalize_one(q, fuzzy=False)   # 별칭·사전 일치만 맨 앞 (오타 추정 'Burp'→'URP' 는 제외)
    freq = _kr_skill_freq(neo4j)
    ql = q.strip().lower()
    # 국내 공고 스킬 이름도 접두어 검색 (Burp Suite 처럼 표준 목록 밖 국내 스킬은 기존 검색에 안 잡힘)
    kr_prefix = [s for s in freq if s.lower().startswith(ql) and s.lower() not in normalizer.ignore]
    cands = list(dict.fromkeys(normalizer.suggest_skills(q, top_n=top_n * 3) + kr_prefix))
    cands.sort(key=lambda s: (s != exact, -freq.get(s, 0)))   # 정확 일치 → 국내 공고 많은 순 → 국내에 없는 스킬
    return {"suggestions": cands[:top_n], "query": q}


@router.post("/normalize")
def normalize_skills(req: NormalizeRequest):
    """입력 스킬 목록을 canonical 이름으로 정규화."""
    normalizer = get_normalizer()
    result = []
    for raw in req.skills:
        canonical = normalizer.normalize_skill_list([raw])
        result.append({
            "input": raw,
            "canonical": canonical[0] if canonical else None,
            "matched": len(canonical) > 0,
        })
    return {"results": result}


@router.get("/presets")
def list_skill_presets(
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_pg_session)],
):
    uid = current_user["sub"]
    rows = (
        db.query(UserSkillPresetORM)
        .filter(UserSkillPresetORM.user_id == uid)
        .order_by(UserSkillPresetORM.created_at.desc())
        .all()
    )
    return {"presets": [_preset_to_out(r) for r in rows]}


@router.post("/presets")
def create_skill_preset(
    req: SkillPresetCreate,
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_pg_session)],
):
    uid = current_user["sub"]
    name = (req.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="프리셋 이름을 입력하세요")
    if len(name) > 120:
        raise HTTPException(status_code=422, detail="이름은 120자 이하로 해주세요")

    normalizer = get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills or [])
    if not canonical:
        raise HTTPException(status_code=422, detail="저장할 수 있는 스킬이 없습니다 (정규화 결과 없음)")

    cnt = db.query(UserSkillPresetORM).filter(UserSkillPresetORM.user_id == uid).count()
    if cnt >= _MAX_PRESETS_PER_USER:
        raise HTTPException(
            status_code=400,
            detail=f"프리셋은 최대 {_MAX_PRESETS_PER_USER}개까지 저장할 수 있습니다",
        )

    row = UserSkillPresetORM(
        user_id=uid,
        name=name,
        skills=json.dumps(canonical, ensure_ascii=False),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"preset": _preset_to_out(row)}


@router.delete("/presets/{preset_id}")
def delete_skill_preset(
    preset_id: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_pg_session)],
):
    uid = current_user["sub"]
    row = (
        db.query(UserSkillPresetORM)
        .filter(UserSkillPresetORM.preset_id == preset_id, UserSkillPresetORM.user_id == uid)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="프리셋을 찾을 수 없습니다")
    db.delete(row)
    db.commit()
    return {"deleted": preset_id}


@router.get("/user")
def get_user_skills(
    current_user: Annotated[dict, Depends(get_current_user)],
    neo4j=Depends(neo4j_session),
):
    result = neo4j.run(
        """
        MATCH (u:User {user_id: $uid})-[:HAS_SKILL]->(s:Skill)
        RETURN s.name AS name, s.importance_score AS score
        ORDER BY score DESC
        """,
        uid=current_user["sub"],
    )
    return {"skills": [{"name": r["name"], "importance_score": r["score"]} for r in result]}


@router.post("/user")
def add_user_skill(
    req: SkillAddRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    """스킬 추가 후 user_emb 즉시 재계산."""
    normalizer = get_normalizer()
    canonical = normalizer.normalize_skill_list([req.skill])
    if not canonical:
        raise HTTPException(status_code=422, detail=f"'{req.skill}'을 인식할 수 없는 스킬입니다")

    skill_name = canonical[0]
    neo4j.run(
        """
        MATCH (u:User {user_id: $uid})
        MERGE (s:Skill {name: $skill})
        ON CREATE SET s.importance_score = 0.0,
                      s.cluster_id = -1,
                      s.momentum_score = 0.0
        MERGE (u)-[:HAS_SKILL]->(s)
        MERGE (s)-[:rev_HAS_SKILL]->(u)
        """,
        uid=current_user["sub"], skill=skill_name,
    )
    _recompute_user_emb(current_user["sub"], neo4j, store)
    return {"added": skill_name}


@router.delete("/user/{skill_name}")
def remove_user_skill(
    skill_name: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    """스킬 삭제 후 user_emb 즉시 재계산."""
    neo4j.run(
        """
        MATCH (u:User {user_id: $uid})-[r:HAS_SKILL]->(s:Skill {name: $skill})
        DELETE r
        WITH u, s
        MATCH (s)-[r2:rev_HAS_SKILL]->(u)
        DELETE r2
        """,
        uid=current_user["sub"], skill=skill_name,
    )
    _recompute_user_emb(current_user["sub"], neo4j, store)
    return {"removed": skill_name}
