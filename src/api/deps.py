"""
FastAPI 의존성 주입: DB 연결, 모델 로드, 현재 유저
"""

import json
import logging
import os
import pickle
from pathlib import Path
from typing import Annotated, Optional

import numpy as np
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from neo4j import GraphDatabase, Driver
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session

from src.api.auth import decode_token
from src.common.model_meta import ModelMeta, default_meta_path
from src.common.project_config import (
    get_gnn_artifact_paths,
    get_models_dir,
    get_processed_dir,
)
from src.phase1.skill_normalizer import SkillNormalizer

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

# ── SkillNormalizer (L2: 단일 캐시 — 모든 라우터가 공유) ──────────────────────
# 7개 라우터가 각자 _normalizer를 가지면 reload endpoint가 한 곳만 비워서
# 나머지는 옛 alias 사용 → "reload되는 척" 하는 유령 동작이 됨.
# 여기서 한 곳에 캐시하고 모든 라우터가 import해서 쓴다.
_skill_normalizer: Optional[SkillNormalizer] = None


def get_skill_normalizer() -> SkillNormalizer:
    global _skill_normalizer
    if _skill_normalizer is None:
        _skill_normalizer = SkillNormalizer.load().use_service_aliases()
    return _skill_normalizer


# ── Neo4j ────────────────────────────────────────────────────────────────────
_neo4j_driver: Optional[Driver] = None

def get_neo4j_driver() -> Driver:
    global _neo4j_driver
    if _neo4j_driver is None:
        _neo4j_driver = GraphDatabase.driver(
            os.getenv("NEO4J_URI", "bolt://localhost:7687"),
            auth=(
                os.getenv("NEO4J_USER", "neo4j"),
                os.getenv("NEO4J_PASSWORD", ""),
            ),
        )
    return _neo4j_driver

def neo4j_session():
    driver = get_neo4j_driver()
    with driver.session() as session:
        yield session

# ── PostgreSQL ───────────────────────────────────────────────────────────────
_pg_engine = None
_SessionLocal = None

def get_pg_engine():
    global _pg_engine, _SessionLocal
    if _pg_engine is None:
        url = (os.getenv("POSTGRES_URL") or "").strip()
        if not url:
            url = "postgresql://jobfit:jobfit_password@localhost:5432/jobfit"
            logger.warning(
                "POSTGRES_URL 미설정 — 로컬 개발용 기본 URL 사용. 운영 시 .env 에 실제 URL을 넣으세요."
            )
        _pg_engine = create_engine(url, pool_pre_ping=True)  # DB 컨테이너가 다시 켜져도 끊긴 연결 재사용 안 함 (run-package cdf2813)
        _SessionLocal = sessionmaker(bind=_pg_engine)
    return _pg_engine

def get_pg_session() -> Session:
    get_pg_engine()
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ── GNN 모델 + 임베딩 ─────────────────────────────────────────────────────────
class ModelStore:
    """앱 시작 시 1회 로드, 이후 재사용.
    서비스는 학습된 GNN 의 출력(스킬 임베딩)만 쓴다 — weights.pt 로 모델을 다시 만들지 않는다
    (2026-11-20: 만들던 모델은 아무도 읽지 않는 User.embedding 계산에만 쓰여서 삭제)."""
    def __init__(self):
        self.job_embeddings: Optional[np.ndarray] = None
        self.skill_embeddings: Optional[np.ndarray] = None
        # A1-2 wiring: train-only embedding (C4 차단용 평가 전용)
        self.job_embeddings_eval: Optional[np.ndarray] = None
        self.skill_embeddings_eval: Optional[np.ndarray] = None
        self.node_id_map: Optional[dict] = None
        self.model_config: Optional[dict] = None
        self.canonical_skills: Optional[list] = None
        # ModelMeta — 산출물 차원/버전/trained 여부
        self.meta: Optional[ModelMeta] = None
        self.meta_issues: list[str] = []
        # 2026-10-07: /jobs/match 후보용 (공고 job_id 목록, 공고 스킬 mean-pool 행렬, 공고 직군 배열, 스킬 IDF 함수[2026-11-19])
        # — jobs._job_skill_index 가 첫 요청 때 채움
        self.job_skill_index: Optional[tuple] = None

    def load(self):
        self.job_skill_index = None  # 모델이 바뀌면 스킬 임베딩도 바뀜 → 재계산
        paths = get_gnn_artifact_paths()
        config_path = paths["model_config"]

        # v0.2: weights.pt 만 있고 임베딩/노드맵이 없는 상태(새로 clone 한 직후 등)에서 부팅이 FileNotFoundError 로
        #       죽던 문제 → 필수 산출물이 하나라도 없으면 GNN 비활성(콜드스타트 폴백)으로 계속 기동
        missing = [k for k in ("embeddings", "skill_embeddings", "node_id_map", "model_config") if not paths[k].exists()]
        if missing:
            logger.warning("GNN 산출물 누락 %s — GNN 서빙 비활성화 (Phase 4 재실행 필요)", missing)
            return

        with open(config_path, encoding="utf-8") as f:
            self.model_config = json.load(f)

        self.job_embeddings = np.load(paths["embeddings"])
        self.skill_embeddings = np.load(paths["skill_embeddings"])

        # A1-2 wiring: train-only embedding 별도 로드 (있으면). evaluator 가 이걸 사용.
        from pathlib import Path
        models_dir = get_models_dir()
        eval_job_path   = models_dir / "embeddings_train_only.npy"
        eval_skill_path = models_dir / "skill_embeddings_train_only.npy"
        if eval_job_path.exists() and eval_skill_path.exists():
            self.job_embeddings_eval   = np.load(eval_job_path)
            self.skill_embeddings_eval = np.load(eval_skill_path)
            logger.info(
                "train-only 평가용 embedding 로드: job=%s, skill=%s",
                self.job_embeddings_eval.shape, self.skill_embeddings_eval.shape,
            )
        else:
            logger.warning(
                "train-only 평가용 embedding 없음 — evaluator V4 는 서빙용 embedding 사용 (eval leakage 발생). "
                "Phase 4 재학습으로 생성 필요."
            )

        with open(paths["node_id_map"], "rb") as f:
            self.node_id_map = pickle.load(f)

        self.canonical_skills = self.node_id_map.get("canonical_skills", [])

        # ── ModelMeta 로드 + 검증 ────────────────────────────────────────
        meta_path = default_meta_path(get_models_dir())
        if meta_path.exists():
            try:
                self.meta = ModelMeta.load(meta_path)
                canonical_path = get_processed_dir() / "canonical_skills.json"
                self.meta_issues = self.meta.validate(
                    canonical_skills_path=canonical_path,
                    n_skills_actual=self.skill_embeddings.shape[0],
                    n_jobs_actual=self.job_embeddings.shape[0],
                    strict=False,
                )
                for issue in self.meta_issues:
                    logger.warning("ModelMeta: %s", issue)
                if not self.meta.trained:
                    logger.warning(
                        "ModelMeta.trained=False — Mock 임베딩 사용 중. 추천 품질 보장 안 됨."
                    )
            except Exception as e:
                logger.warning("ModelMeta 로드 실패: %s", e)
        else:
            logger.warning(
                "model_meta.json 없음 — 산출물 일관성 검증 비활성화. "
                "Phase4 (또는 run_phase4_mock) 재실행 권장."
            )

        logger.info(f"학습된 스킬 임베딩 로드 완료: skill_emb={self.skill_embeddings.shape}")

    @property
    def ready(self) -> bool:
        return self.skill_embeddings is not None and self.node_id_map is not None


model_store = ModelStore()


def get_model_store() -> ModelStore:
    return model_store


# ── 현재 유저 ────────────────────────────────────────────────────────────────
async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_pg_session)],
):
    payload = decode_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="유효하지 않은 토큰",
        )
    return payload
