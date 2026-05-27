"""
Phase 4: GNN 학습 실행 스크립트

실행:
  python run_phase4.py
  python run_phase4.py --epochs 200

산출물 (models/):
  - weights.pt                          (모델 가중치)
  - embeddings.npy                      (N_jobs × 128, 서빙용 — 전체 그래프 forward)
  - skill_embeddings_trained.npy        (N_skills × 128, 서빙용)
  - embeddings_train_only.npy           (N_jobs × 128, 평가용 — C4 누수 차단, train edges only)
  - skill_embeddings_train_only.npy     (N_skills × 128, 평가용)
  - node_id_map.pkl                     (노드 ID 매핑 + job_groups)
  - model_meta.json                     (E13: 아티팩트 무결성 메타데이터)
"""

import argparse
import logging
import os

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase4")

from src.phase4.data_builder import build_hetero_data
from src.phase4.trainer import train, save_artifacts


def get_driver():
    uri      = os.getenv("NEO4J_URI",      "bolt://localhost:7687")
    user     = os.getenv("NEO4J_USER",     "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    return GraphDatabase.driver(uri, auth=(user, password))


def run(epochs: int = 100, use_group_split: bool = True) -> None:
    """
    C6/C15 수정: default 를 group split ON 으로 변경.
    이전(False)은 random pair split 으로 template leakage 발생 → inflated metric.
    legacy 비교가 필요하면 --legacy-split 으로 끌 수 있음.
    """
    # ── 데이터 준비 ────────────────────────────────────────────────────────
    logger.info("=" * 50)
    logger.info("Step 1: Neo4j → PyG HeteroData 변환")
    driver = get_driver()
    driver.verify_connectivity()

    data, node_id_map = build_hetero_data(driver)
    driver.close()

    logger.info(f"노드 타입: {list(data.node_types)}")
    logger.info(f"엣지 타입: {list(data.edge_types)}")

    # ── GNN 학습 ──────────────────────────────────────────────────────────
    import torch as _torch
    _device = "cuda" if _torch.cuda.is_available() else "cpu"
    logger.info("=" * 50)
    logger.info(f"Step 2: GNN 학습 ({_device.upper()}, {epochs} epochs)")
    model, best_state, train_mp_edge_dict = train(
        data,
        node_id_map,
        epochs=epochs,
        device_str=_device,
        use_group_split=use_group_split,
    )

    # ── 저장 ──────────────────────────────────────────────────────────────
    # C4: train_mp_edge_dict 를 전달하여 평가용 train-only embedding 별도 저장
    logger.info("=" * 50)
    logger.info("Step 3: 산출물 저장")
    save_artifacts(model, best_state, data, node_id_map, train_mp_edge_dict=train_mp_edge_dict)

    # E13: ModelMeta 저장 — 서빙 시 아티팩트 무결성 검증용
    # 시그니처: build(*, version, canonical_skills_path, n_jobs, skill_dim, job_dim, company_dim, output_dim, sources, trained)
    logger.info("=" * 50)
    logger.info("Step 4: ModelMeta 저장")
    from datetime import datetime
    from pathlib import Path
    from src.common.model_meta import ModelMeta
    from src.common.project_config import get_processed_dir, get_models_dir

    canonical_path = get_processed_dir() / "canonical_skills.json"
    if not canonical_path.exists():
        logger.error(
            "ModelMeta 저장 불가: canonical_skills.json 없음 (%s). "
            "Phase 1 먼저 실행하세요.", canonical_path,
        )
    else:
        n_jobs = len(node_id_map.get("job", {}))
        skill_dim   = int(data["skill"].x.shape[1])    # E2: 386
        job_dim     = int(data["job"].x.shape[1])
        company_dim = int(data["company"].x.shape[1])
        output_dim  = int(model.output_dim)

        try:
            meta = ModelMeta.build(
                version=datetime.now().strftime("phase4-%Y%m%d-%H%M"),
                canonical_skills_path=canonical_path,
                n_jobs=n_jobs,
                skill_dim=skill_dim,
                job_dim=job_dim,
                company_dim=company_dim,
                output_dim=output_dim,
                sources=["kaggle"],
                trained=True,
            )
            meta.save(get_models_dir() / "model_meta.json")
            logger.info(
                f"ModelMeta 저장 완료: version={meta.version}, "
                f"n_skills={meta.n_skills}, n_jobs={meta.n_jobs}, "
                f"skill_dim={meta.skill_dim}, output_dim={meta.output_dim}"
            )
        except Exception as e:
            logger.error("ModelMeta 저장 실패: %s", e)
            raise  # 메타 저장 실패는 silent로 두지 않음 — 산출물 무결성 보장 못 함

    logger.info("=" * 50)
    logger.info("Phase 4 완료")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JobFit Phase 4 GNN 학습")
    parser.add_argument("--epochs", type=int, default=100, help="학습 에폭 수")
    parser.add_argument(
        "--legacy-split", action="store_true",
        help="random pair split 사용 (이전 default — template leakage 발생 가능, ablation 비교용)",
    )
    args = parser.parse_args()
    # C6: default 는 group split ON. --legacy-split 으로 끔.
    run(epochs=args.epochs, use_group_split=not args.legacy_split)
