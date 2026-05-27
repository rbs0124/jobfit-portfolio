"""
인증 라우터: 회원가입 / 로그인 / 내 프로필
회원가입 시 PostgreSQL + Neo4j 이중 쓰기 (보상 트랜잭션 포함)
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from src.api.auth import hash_password, verify_password, create_access_token
from src.api.deps import (
    get_current_user,
    get_model_store,
    get_pg_session,
    ModelStore,
    neo4j_session,
)
from src.api.models.user import (
    UserORM,
    RegisterRequest,
    LoginRequest,
    TokenResponse,
    UserProfile,
    MeUpdateRequest,
)
from src.api.deps import get_skill_normalizer as get_normalizer  # L2: 공유 캐시
from src.api.routers.skills import _recompute_user_emb

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

from src.common.categories import ALLOWED_JOB_CATEGORIES, validate_job_category

ALLOWED_TARGET_CATEGORIES = ALLOWED_JOB_CATEGORIES


def _coerce_target_category(raw: str | None) -> str | None:
    """빈 문자열 → None. 값이 있으면 허용 목록만 통과."""
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return None
    return validate_job_category(s)


def _replace_user_skills_neo4j(uid: str, canonical: list[str], neo4j) -> None:
    neo4j.run(
        """
        MATCH (u:User {user_id: $uid})
        OPTIONAL MATCH (u)-[r:HAS_SKILL]->(:Skill)
        DELETE r
        """,
        uid=uid,
    )
    neo4j.run(
        """
        MATCH (u:User {user_id: $uid})
        OPTIONAL MATCH (:Skill)-[r2:rev_HAS_SKILL]->(u)
        DELETE r2
        """,
        uid=uid,
    )
    if not canonical:
        return
    neo4j.run(
        """
        MATCH (u:User {user_id: $uid})
        UNWIND $skills AS skill_name
        MATCH (s:Skill {name: skill_name})
        MERGE (u)-[:HAS_SKILL]->(s)
        MERGE (s)-[:rev_HAS_SKILL]->(u)
        """,
        uid=uid,
        skills=canonical,
    )


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(
    req: RegisterRequest,
    db: Annotated[Session, Depends(get_pg_session)],
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    tc = _coerce_target_category(req.target_category)

    if db.query(UserORM).filter_by(email=req.email).first():
        raise HTTPException(status_code=409, detail="이미 존재하는 이메일")

    user = UserORM(email=req.email, hashed_pw=hash_password(req.password), name=req.name)
    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except Exception as e:
        db.rollback()
        err_str = str(e)
        if "UniqueViolation" in err_str or "unique" in err_str.lower():
            raise HTTPException(status_code=409, detail="이미 존재하는 이메일입니다")
        raise HTTPException(status_code=500, detail="DB 저장 실패")

    canonical = []
    if req.skills:
        normalizer = get_normalizer()
        canonical = normalizer.normalize_skill_list(req.skills)

    try:
        neo4j.run(
            """
            MERGE (u:User {user_id: $uid})
            SET u.email = $email, u.name = $name, u.target_category = $tc
            """,
            uid=user.user_id,
            email=user.email,
            name=user.name,
            tc=tc,
        )
        if canonical:
            _replace_user_skills_neo4j(user.user_id, canonical, neo4j)
        _recompute_user_emb(user.user_id, neo4j, store)
    except Exception as e:
        logger.error(f"Neo4j 쓰기 실패, PostgreSQL 롤백: {e}", exc_info=True)
        db.delete(user)
        db.commit()
        hint = str(e).strip()
        if len(hint) > 220:
            hint = hint[:217] + "…"
        raise HTTPException(
            status_code=500,
            detail=(
                "그래프 DB(Neo4j)에 프로필을 저장하지 못했습니다. Neo4j 실행·연결·스킬 노드 데이터를 확인하세요."
                + (f" ({hint})" if hint else "")
            ),
        )

    token = create_access_token(user.user_id, user.email)
    return TokenResponse(access_token=token, user_id=user.user_id)


@router.post("/login", response_model=TokenResponse)
def login(
    req: LoginRequest,
    db: Annotated[Session, Depends(get_pg_session)],
):
    user = db.query(UserORM).filter_by(email=req.email).first()
    if not user or not verify_password(req.password, user.hashed_pw):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호 오류")

    token = create_access_token(user.user_id, user.email)
    return TokenResponse(access_token=token, user_id=user.user_id)


@router.get("/me", response_model=UserProfile)
def get_me(
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_pg_session)],
    neo4j=Depends(neo4j_session),
):
    uid = current_user["sub"]
    user = db.query(UserORM).filter_by(user_id=uid).first()
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다")

    rec = neo4j.run(
        """
        MATCH (u:User {user_id: $uid})
        OPTIONAL MATCH (u)-[:HAS_SKILL]->(s:Skill)
        RETURN u.target_category AS target_category, collect(s.name) AS skills
        """,
        uid=uid,
    ).single()
    if not rec:
        skills, tc = [], None
    else:
        raw_skills = rec["skills"] or []
        skills = sorted({x for x in raw_skills if x})
        tc = rec.get("target_category")

    return UserProfile(
        user_id=user.user_id,
        email=user.email,
        name=user.name or "",
        skills=skills,
        target_category=tc,
    )


@router.patch("/me", response_model=UserProfile)
def patch_me(
    req: MeUpdateRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_pg_session)],
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    uid = current_user["sub"]
    user = db.query(UserORM).filter_by(user_id=uid).first()
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다")

    payload = req.model_dump(exclude_unset=True)

    if "name" in payload:
        # D8 수정: PG commit 후 Neo4j 실패 시 이중 쓰기 불일치 → PG 보상 트랜잭션 추가
        prev_name = user.name
        user.name = payload["name"] or None
        db.commit()
        db.refresh(user)
        try:
            neo4j.run(
                "MATCH (u:User {user_id: $uid}) SET u.name = $name",
                uid=uid,
                name=user.name or "",
            )
        except Exception as e:
            # 보상: PG를 이전 값으로 되돌림
            user.name = prev_name
            db.commit()
            logger.error("Neo4j name 갱신 실패 — PG rollback 수행: %s", e)
            raise HTTPException(status_code=503, detail="이름 갱신 실패 (Neo4j) — 변경 취소됨")

    # A6-2 수정: Neo4j 단독 갱신 필드도 실패 시 명시적 503. silent partial success 차단.
    if "target_category" in payload:
        tc = _coerce_target_category(payload.get("target_category"))
        try:
            neo4j.run(
                "MATCH (u:User {user_id: $uid}) SET u.target_category = $tc",
                uid=uid, tc=tc,
            )
        except Exception as e:
            logger.error("Neo4j target_category 갱신 실패: %s", e)
            raise HTTPException(status_code=503, detail="target_category 갱신 실패 (Neo4j)")

    if "skills" in payload:
        sk = payload["skills"] or []
        normalizer = get_normalizer()
        canonical = normalizer.normalize_skill_list(sk) if sk else []
        try:
            _replace_user_skills_neo4j(uid, canonical, neo4j)
            _recompute_user_emb(uid, neo4j, store)
        except Exception as e:
            logger.error("Neo4j skills 갱신 실패: %s", e)
            raise HTTPException(status_code=503, detail="skills 갱신 실패 (Neo4j)")

    return get_me(current_user=current_user, db=db, neo4j=neo4j)
