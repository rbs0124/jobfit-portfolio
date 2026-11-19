"""
FastAPI 의존성 주입: DB 연결, 모델 로드, 현재 유저
"""

import json
import logging
import os
import pickle
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Optional

import numpy as np
import torch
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
from src.phase4.model import JobFitGNN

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


def reload_skill_normalizer() -> SkillNormalizer:
    """L2: 모든 라우터가 동일 캐시 참조하므로 이 한 번의 None화로 전체 reload."""
    global _skill_normalizer
    _skill_normalizer = None
    return get_skill_normalizer()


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
        _pg_engine = create_engine(url)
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
    """앱 시작 시 1회 로드, 이후 재사용"""
    def __init__(self):
        self.model: Optional[JobFitGNN] = None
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
        weights_path = paths["weights"]
        config_path = paths["model_config"]

        if not weights_path.exists():
            logger.warning("GNN weights 없음 (%s) — GNN 서빙 비활성화", weights_path)
            return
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

        state = torch.load(weights_path, map_location="cpu")
        n_clusters = self.model_config.get("n_clusters", 16)

        # 동적 dim 추론 — E2 이후 skill_feat이 SBERT(384) + importance + cluster = 386d.
        # 하드코딩 384는 RuntimeError(state_dict shape mismatch)를 발생시킨다.
        # 우선순위: weights.pt 안의 *_proj.weight 입력 차원 → model_config → fallback
        # ─ except Exception: pass 는 silent fail 이 아니라 의도된 fallback chain:
        #   (1) state_dict 키가 없거나 weights.pt 가 이전 형식이면 skip → (2) model_config 시도 → (3) hardcoded default.
        #   세 단계 모두 실패하면 아래 load_state_dict 에서 명시적 RuntimeError + logger.error 로 차단.
        skill_dim_inferred = None
        try:
            w = state["model"]["skill_proj.weight"]
            skill_dim_inferred = int(w.shape[1])
        except Exception:
            pass  # fallback chain — model_config.skill_feat_dim 또는 386 사용
        skill_dim = skill_dim_inferred or self.model_config.get("skill_feat_dim") or 386
        job_dim_inferred = None
        try:
            w = state["model"]["job_proj.weight"]
            job_dim_inferred = int(w.shape[1])
        except Exception:
            pass  # fallback chain
        company_dim_inferred = None
        try:
            w = state["model"]["company_proj.weight"]
            company_dim_inferred = int(w.shape[1])
        except Exception:
            pass  # fallback chain

        self.model = JobFitGNN(
            skill_dim=skill_dim,
            job_dim=job_dim_inferred or 128,
            company_dim=company_dim_inferred or (25 + n_clusters),
            hidden_dim=self.model_config.get("gnn_hidden_dim", 256),
            output_dim=self.model_config.get("gnn_output_dim", 128),
            # 2026-10-07: residual 구조로 학습된 weights 는 skip 층을 가짐 → 자동 감지 (aggr 는 파라미터에 영향 없음)
            residual=any(k.startswith("skip.") for k in state["model"]),
        )
        try:
            self.model.load_state_dict(state["model"])
        except RuntimeError as e:
            logger.error(
                "GNN state_dict load 실패 — 학습 시 차원과 불일치. "
                "Phase 4 재학습 또는 weights.pt 갱신 필요. detail=%s", e
            )
            self.model = None
            return
        self.model.eval()
        logger.info(f"GNN 모델 로드 완료: job_emb={self.job_embeddings.shape}")

    @property
    def ready(self) -> bool:
        return self.model is not None and self.job_embeddings is not None

    # ── A1+A2+D1 정리: GNN 런타임 사용 경로 ──────────────────────────────────
    # encode_user_via_gnn 는 self.model.encode_user(skill_embs) 를 호출하지만,
    # encode_user 본문은 SAGEConv 가 아니라 mean(dim=0) — 즉 호출 chain 만 통일됨.
    # 실제 runtime GraphSAGE forward 토글(use_gnn=True 라우터 옵션) 은 현재 미구현. REFACTORING_PROPOSAL Step 2.
    #         "GNN으로 사전 학습된 임베딩을 caching하여 사용" 으로 정직하게 표기.
    def encode_user_via_gnn(self, user_skill_names: list[str]) -> "np.ndarray | None":
        """
        D7: user 표현을 model.encode_user() 로 계산. 현재는 mean-pool 근사이지만,
        encode_user 구현을 SAGEConv 호출로 확장해도 호출처는 동일하게 유지된다.
        skill_embeddings (캐싱된 GNN 출력)을 입력으로 사용.
        """
        if self.skill_embeddings is None or self.model is None:
            return None
        skill_to_idx = (self.node_id_map or {}).get("skill", {})
        idxs = [skill_to_idx[s] for s in user_skill_names if s in skill_to_idx]
        if not idxs:
            return None
        embs = torch.tensor(self.skill_embeddings[idxs], dtype=torch.float)
        with torch.no_grad():
            u = self.model.encode_user(embs)  # 진짜 호출 — encode_user 더 이상 dead 아님
        return u.numpy()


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
