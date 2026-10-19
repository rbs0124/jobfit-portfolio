"""
Phase 4: GNN 학습 실행 스크립트

실행:
  python run_phase4.py
  python run_phase4.py --epochs 200
  python run_phase4.py --epochs 300 --select-by last          # 붕괴 진단 (조기종료 없이 끝까지)
  python run_phase4.py --predictor mlp --patience 10           # v0.1 G1 재현
  python run_phase4.py --legacy-split --epochs 300 --select-by last   # G4 재현 (template 누수 있음)
  JOBFIT_GROUP_MODE=template python run_phase4.py              # 그룹 기준 지정 (auto|title|company_title|template)

산출물 (models/):
  - weights.pt                          (모델 가중치)
  - embeddings.npy                      (N_jobs × 128, 서빙용 — 전체 그래프 forward)
  - skill_embeddings_trained.npy        (N_skills × 128, 서빙용)
  - embeddings_train_only.npy           (N_jobs × 128, 평가용 — C4 누수 차단, train edges only)
  - skill_embeddings_train_only.npy     (N_skills × 128, 평가용)
  - node_id_map.pkl                     (노드 ID 매핑 + job_groups)
  - model_meta.json                     (E13: 아티팩트 무결성 메타데이터)
  - split_info.json                     (v0.2: 분할 정보 + 검증 그룹 공고 목록 + 최종 붕괴 지표)
  - training_log.json                   (v0.2: epoch 별 loss / 붕괴 지표)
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


def run(
    epochs: int = 100,
    use_group_split: bool = True,
    predictor: str = "cosine",
    select_by: str = "val_loss",
    patience: int = 10,
    seed: int = 42,
    lr: float = 1e-3,
    residual: bool = False,
    aggr: str = "sum",
    infonce_weight: float = 0.0,
    sbert_reg_weight: float = 0.0,
    message_passing: bool = True,
    job_nce_weight: float = 0.0,
) -> None:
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
        predictor_kind=predictor,
        select_by=select_by,
        patience=patience,
        seed=seed,
        lr=lr,
        residual=residual,
        aggr=aggr,
        infonce_weight=infonce_weight,
        sbert_reg_weight=sbert_reg_weight,
        message_passing=message_passing,
        job_nce_weight=job_nce_weight,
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
                sources=sorted(set(node_id_map.get("job_sources") or ["kaggle"])),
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

    # v0.2: skill 피처 차원이 클러스터 one-hot 으로 가변 → model_config 의 skill_feat_dim 을 실제 값으로 갱신
    try:
        import json as _json
        from src.common.project_config import PROJECT_ROOT
        cfg_path = PROJECT_ROOT / "config" / "model_config.json"
        cfg = _json.load(open(cfg_path, encoding="utf-8")) if cfg_path.exists() else {}
        cfg["skill_feat_dim"] = int(data["skill"].x.shape[1])
        cfg["company_feat_dim"] = int(data["company"].x.shape[1])
        with open(cfg_path, "w", encoding="utf-8") as f:
            _json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception as e:  # 설정 갱신 실패는 학습 결과에 영향 없음 — 경고만
        logger.warning("model_config.json 차원 갱신 실패: %s", e)

    logger.info("=" * 50)
    logger.info("Phase 4 완료")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JobFit Phase 4 GNN 학습")
    parser.add_argument("--epochs", type=int, default=100, help="학습 에폭 수")
    parser.add_argument(
        "--legacy-split", action="store_true",
        help="random pair split 사용 (이전 default — template leakage 발생 가능, ablation 비교용)",
    )
    parser.add_argument("--predictor", choices=["cosine", "mlp"], default="cosine",
                        help="링크 예측기. cosine(기본, 서빙 cosine 검색과 일치) / mlp(v0.1 G1)")
    parser.add_argument("--select-by", choices=["val_loss", "last"], default="val_loss",
                        help="모델 선택. val_loss(조기종료) / last(마지막 epoch, 붕괴 진단용)")
    parser.add_argument("--patience", type=int, default=10, help="조기종료 patience (0 = 끔)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--residual", action="store_true",
                        help="(2026-10-07 실험) 입력 피처 보존 skip + gate·GNN 출력 (model.JobFitGNN 참고). 기본: 끔")
    parser.add_argument("--aggr", choices=["sum", "mean"], default="sum", help="HeteroConv 관계별 합산 방식 (기본 sum)")
    parser.add_argument("--infonce", type=float, default=0.0,
                        help="(2026-10-07 2단계) 공고 스킬 집합 InfoNCE 손실 가중치. 0 = 끔")
    parser.add_argument("--sbert-reg", type=float, default=0.0,
                        help="(2026-10-07 2단계) 스킬 쌍 cos 를 SBERT 공간에 묶는 정규화 가중치. 0 = 끔")
    parser.add_argument("--no-mp", action="store_true",
                        help="(2026-10-08 ablation, --residual 필요) 메시지 전달 없이 skip 경로만 학습")
    parser.add_argument("--job-nce", type=float, default=0.0,
                        help="(2026-10-08 B) 스킬 부분집합 평균 ↔ 공고 노드 임베딩 InfoNCE 가중치. 0 = 끔")
    args = parser.parse_args()
    # C6: default 는 group split ON. --legacy-split 으로 끔.
    run(
        epochs=args.epochs, use_group_split=not args.legacy_split, predictor=args.predictor,
        select_by=args.select_by, patience=args.patience, seed=args.seed, lr=args.lr,
        residual=args.residual, aggr=args.aggr,
        infonce_weight=args.infonce, sbert_reg_weight=args.sbert_reg,
        message_passing=not args.no_mp, job_nce_weight=args.job_nce,
    )
