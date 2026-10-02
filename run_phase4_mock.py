"""
Phase 4 Mock — 학습 없이 초기 가중치로 아티팩트 저장
API 엔드포인트 동작 확인용 (정확도 보장 없음)
"""

import json
import logging
import pickle
from datetime import datetime
from pathlib import Path

import numpy as np
import torch
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase4_mock")

from src.phase4.model import JobFitGNN, LinkPredictor
from src.common.model_meta import ModelMeta, default_meta_path

# 하드코딩 금지 — PROJECT_ROOT 기반
from src.common.project_config import get_processed_dir, get_models_dir
MODELS_DIR = get_models_dir()
PROCESSED  = get_processed_dir()
MODELS_DIR.mkdir(exist_ok=True)


def run():
    # ── Step 1: pkl에서 job/skill 목록 로드 (Neo4j 불필요) ─────────────────
    logger.info("=" * 50)
    logger.info("Step 1: processed 파일에서 ID 목록 로드")

    with open(PROCESSED / "canonical_skills.json", encoding="utf-8") as f:
        skills = json.load(f)

    with open(PROCESSED / "jobs_phase1.pkl", "rb") as f:
        df = pickle.load(f)

    job_ids = df["job_id"].astype(str).tolist()
    n_jobs   = len(job_ids)
    n_skills = len(skills)
    logger.info(f"  jobs={n_jobs}, skills={n_skills}")

    # node_id_map 구성
    node_id_map = {
        "job":   {jid: i for i, jid in enumerate(job_ids)},
        "skill": {s: i  for i, s   in enumerate(skills)},
        # v0.2: 실제 Phase4 산출물과 같은 키 (health 의 스킬 수 등)
        "canonical_skills": skills,
        "job_categories": df["category"].astype(str).tolist() if "category" in df.columns else [],
        "job_sources": df["source"].astype(str).tolist() if "source" in df.columns else ["kaggle"] * n_jobs,
    }

    # ── Step 2: 모델 초기화 (학습 없음, random weights) ────────────────────
    # L3: real Phase4(E2)의 skill_feat_dim=386, company_dim=25+n_clusters 와 정합
    logger.info("=" * 50)
    logger.info("Step 2: 모델 초기화 (random weights, 학습 스킵)")
    # model_config.json에서 차원 읽기 — Phase 3 미실행이어도 default 16
    try:
        from src.common.project_config import PROJECT_ROOT
        with open(PROJECT_ROOT / "config" / "model_config.json", encoding="utf-8") as f:
            _cfg = json.load(f)
        SKILL_DIM   = int(_cfg.get("skill_feat_dim", 386))
        N_CLUSTERS  = int(_cfg.get("n_clusters", 16))
    except Exception:
        SKILL_DIM, N_CLUSTERS = 386, 16
    JOB_DIM     = 128
    COMPANY_DIM = 25 + N_CLUSTERS
    model     = JobFitGNN(SKILL_DIM, JOB_DIM, COMPANY_DIM, hidden_dim=256, output_dim=128)
    predictor = LinkPredictor(128)
    model.eval()

    best_state = {
        "model":     {k: v.cpu().clone() for k, v in model.state_dict().items()},
        "predictor": {k: v.cpu().clone() for k, v in predictor.state_dict().items()},
    }

    # ── Step 3: 랜덤 임베딩 생성 (포워드 패스 불필요 — 메모리 절약) ────────
    logger.info("=" * 50)
    logger.info("Step 3: 랜덤 임베딩 생성")
    rng = np.random.default_rng(42)
    job_embeddings           = rng.standard_normal((n_jobs,   128)).astype(np.float32)
    skill_embeddings_trained = rng.standard_normal((n_skills, 128)).astype(np.float32)
    # L2 정규화 (cosine 검색과 동일하게)
    job_embeddings   /= np.linalg.norm(job_embeddings,   axis=1, keepdims=True) + 1e-9
    skill_embeddings_trained /= np.linalg.norm(skill_embeddings_trained, axis=1, keepdims=True) + 1e-9
    logger.info(f"  job_embeddings:   {job_embeddings.shape}")
    logger.info(f"  skill_embeddings: {skill_embeddings_trained.shape}")

    # ── Step 4: 저장 ────────────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 4: 아티팩트 저장")
    # v0.2: 이전 실제 학습의 평가용 임베딩/분할 정보가 남아 있으면 mock 과 섞여 평가가 오염됨 → 삭제
    for stale in ("embeddings_train_only.npy", "skill_embeddings_train_only.npy", "split_info.json", "training_log.json"):
        p = MODELS_DIR / stale
        if p.exists():
            p.unlink()
            logger.info(f"  이전 산출물 삭제: {stale}")
    torch.save(best_state, MODELS_DIR / "weights.pt")
    np.save(MODELS_DIR / "embeddings.npy", job_embeddings)
    np.save(MODELS_DIR / "skill_embeddings_trained.npy", skill_embeddings_trained)
    with open(MODELS_DIR / "node_id_map.pkl", "wb") as f:
        pickle.dump(node_id_map, f)

    # ── Step 5: ModelMeta 저장 (산출물 일관성 검증용) ─────────────────────
    meta = ModelMeta.build(
        version=f"mock_{datetime.now():%Y%m%d_%H%M}",
        canonical_skills_path=PROCESSED / "canonical_skills.json",
        n_jobs=n_jobs,
        skill_dim=SKILL_DIM,
        job_dim=JOB_DIM,
        company_dim=COMPANY_DIM,
        output_dim=128,
        sources=sorted(set(node_id_map["job_sources"])),
        trained=False,  # Mock = 학습 안 함 → API /health에 명시됨
    )
    meta.save(default_meta_path(MODELS_DIR))

    logger.info(f"  저장 완료 → {MODELS_DIR.resolve()}")
    logger.info(f"  ModelMeta version={meta.version}, trained={meta.trained}")
    logger.info("=" * 50)
    logger.info("Phase 4 Mock 완료 — API 서버 테스트 가능 (단, 추천 품질 보장 X)")


if __name__ == "__main__":
    run()
