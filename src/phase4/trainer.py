"""
Phase 4: GNN 학습
- Link Prediction: REQUIRES 엣지를 positive, cross-category 샘플을 negative
- E4: train/val 80/20 분리 → val loss 기준 best 모델 저장
- D3: early stopping (patience=10), best_state None 방지
- LinkPredictor는 학습 시에만 사용; 서빙은 save된 Job/Skill GNN 임베딩만 사용
- 산출물: weights.pt, embeddings.npy (N_jobs × 128), node_id_map.pkl
"""

import logging
import pickle
import random
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch_geometric.data import HeteroData

from src.phase4.model import JobFitGNN, LinkPredictor

logger = logging.getLogger(__name__)

MODELS_DIR = Path("models")
MODELS_DIR.mkdir(exist_ok=True)


def _sample_negatives(
    pos_job_idx: list[int],
    pos_skill_idx: list[int],
    job_categories: list[str],
    n_skills: int,
    neg_ratio: int = 1,
    hard_ratio: float = 0.3,
) -> tuple[list[int], list[int]]:
    """
    Negative Sampling (E4 + D1 개선).
    - Cross-category negative: 다른 직군 Job의 Skill → False Negative 방지
    - Same-category hard negative (hard_ratio 비율): 같은 직군이지만 연결 안 된 쌍
      → 직군 내 미묘한 차이를 학습해 discriminative representation 강화
    """
    pos_set = set(zip(pos_job_idx, pos_skill_idx))
    n_jobs = len(job_categories)

    # 직군별 job 인덱스 그룹
    cat_to_jobs: dict[str, list[int]] = {}
    for i, cat in enumerate(job_categories):
        cat_to_jobs.setdefault(cat, []).append(i)

    neg_jobs, neg_skills = [], []
    attempts = 0
    target = len(pos_job_idx) * neg_ratio
    hard_target = int(target * hard_ratio)   # same-category hard negative 수

    while len(neg_jobs) < target and attempts < target * 15:
        attempts += 1
        j_pos = random.choice(pos_job_idx)
        cat_pos = job_categories[j_pos]
        use_hard = len(neg_jobs) < hard_target and len(cat_to_jobs.get(cat_pos, [])) > 1

        if use_hard:
            # D1: same-category hard negative
            j_neg = random.choice(cat_to_jobs[cat_pos])
        else:
            # cross-category
            other_cats = [c for c in cat_to_jobs if c != cat_pos]
            if not other_cats:
                j_neg = random.randint(0, n_jobs - 1)
            else:
                j_neg = random.choice(cat_to_jobs[random.choice(other_cats)])

        s_neg = random.randint(0, n_skills - 1)
        if (j_neg, s_neg) not in pos_set:
            neg_jobs.append(j_neg)
            neg_skills.append(s_neg)
            pos_set.add((j_neg, s_neg))

    return neg_jobs, neg_skills


def _split_edges(
    pos_job_idx: list[int],
    pos_skill_idx: list[int],
    val_ratio: float = 0.2,
    seed: int = 42,
) -> tuple[tuple[list, list], tuple[list, list]]:
    """E4: 엣지를 train/val로 분리."""
    rng = random.Random(seed)
    pairs = list(zip(pos_job_idx, pos_skill_idx))
    rng.shuffle(pairs)
    split = int(len(pairs) * (1 - val_ratio))
    train_pairs = pairs[:split]
    val_pairs   = pairs[split:]
    train_j = [p[0] for p in train_pairs]
    train_s = [p[1] for p in train_pairs]
    val_j   = [p[0] for p in val_pairs]
    val_s   = [p[1] for p in val_pairs]
    return (train_j, train_s), (val_j, val_s)


def train(
    data: HeteroData,
    node_id_map: dict,
    epochs: int = 100,
    lr: float = 1e-3,
    hidden_dim: int = 256,
    output_dim: int = 128,
    device_str: str = "cpu",
    patience: int = 10,       # D3: early stopping patience
    val_ratio: float = 0.2,   # E4: validation split
    use_group_split: bool = True,    # C6/C15: default ON. (company × title) group split 으로 template leakage 차단. False = legacy random pair split
) -> tuple[JobFitGNN, dict, dict]:
    # 반환: (model, best_state, mp_edge_dict_train_only)
    # mp_edge_dict 는 save_artifacts(train_mp_edge_dict=...) 으로 평가용 임베딩 생성에 사용

    device = torch.device(device_str)
    data = data.to(device)

    skill_dim   = data["skill"].x.shape[1]
    job_dim     = data["job"].x.shape[1]
    company_dim = data["company"].x.shape[1]

    model     = JobFitGNN(skill_dim, job_dim, company_dim, hidden_dim, output_dim).to(device)
    predictor = LinkPredictor(output_dim).to(device)
    optimizer = torch.optim.Adam(
        list(model.parameters()) + list(predictor.parameters()), lr=lr
    )

    # E4: train/val 분리
    edge_idx     = data["job", "requires", "skill"].edge_index
    all_job_idx  = edge_idx[0].tolist()
    all_skill_idx = edge_idx[1].tolist()

    # C6 차단 옵션: group split 활성화 시 (company × title) 단위로 분할 → template leakage 제거.
    # Default(False)는 기존 random pair split — 기존 학습/평가 호환 보장.
    if use_group_split:
        from src.phase4.splitter import stratified_group_split
        job_groups     = node_id_map.get("job_groups")
        job_categories = node_id_map.get("job_categories")
        if not job_groups or not job_categories:
            raise RuntimeError(
                "use_group_split=True 인데 node_id_map 에 job_groups/job_categories 없음. "
                "data_builder.py 최신 버전으로 빌드된 산출물 필요."
            )
        sp = stratified_group_split(
            all_job_idx, all_skill_idx, job_groups, job_categories,
            val_ratio=val_ratio, seed=42,
        )
        train_j = [all_job_idx[i]   for i in sp.train_idx]
        train_s = [all_skill_idx[i] for i in sp.train_idx]
        val_j   = [all_job_idx[i]   for i in sp.val_idx]
        val_s   = [all_skill_idx[i] for i in sp.val_idx]
        logger.info(f"Group split 사용: train_groups={sp.n_groups_train}, val_groups={sp.n_groups_val}")
    else:
        (train_j, train_s), (val_j, val_s) = _split_edges(all_job_idx, all_skill_idx, val_ratio)
    job_categories = node_id_map["job_categories"]
    n_skills = data["skill"].x.shape[0]

    # 가드: train 또는 val이 비면 학습 불가
    if not train_j:
        raise RuntimeError(
            f"학습 엣지 0개 — REQUIRES 엣지가 비어있습니다. Phase 2 적재 확인 필요. "
            f"(전체 엣지={len(all_job_idx)}, val_ratio={val_ratio})"
        )
    if not val_j:
        logger.warning(
            f"val 엣지 0개 (전체={len(all_job_idx)}, val_ratio={val_ratio}) — "
            "val 검증을 train loss로 대체. 데이터셋이 너무 작거나 val_ratio 조정 필요."
        )

    logger.info(
        f"학습 시작: train={len(train_j)}, val={len(val_j)} 엣지, "
        f"{epochs} epochs, patience={patience}, device={device_str}"
    )

    # L1 (데이터 누수 차단): message passing 그래프는 train edge만 사용.
    # data[("job","requires","skill")].edge_index 그대로 쓰면 val edge가 GNN 입력에
    # 흘러들어가 val_loss가 leaky → early stopping이 의미 없는 신호로 작동한다.
    train_req_idx = torch.tensor([train_j, train_s], dtype=torch.long, device=device)
    train_rev_idx = torch.tensor([train_s, train_j], dtype=torch.long, device=device)
    mp_edge_dict = {}
    for et in data.edge_types:
        if et == ("job", "requires", "skill"):
            mp_edge_dict[et] = train_req_idx
        elif et == ("skill", "rev_requires", "job"):
            mp_edge_dict[et] = train_rev_idx
        else:
            # [A1-5 한계 — 부분 차단]
            # CO_OCCURS / PREREQUISITE / HIRES 는 link prediction target 이 아니라
            # representation booster 역할 → 본 차단의 1차 목표(target edge 누수)는 아님.
            # 그러나 val job 노드가 HIRES 를 통해 company 신호를, CO_OCCURS 를 통해 인접 skill 신호를
            # 받을 수는 있다 → 완벽한 누수 차단을 원하면 val job/skill 인덱스가 등장하는 모든
            # edge 를 제거해야 하나, 이는 그래프 구조 자체를 학습마다 재구성하는 큰 변경.
            # 본 라운드는 REQUIRES (target edge) 차단만 적용. 완전 차단은 REFACTORING_PROPOSAL 의
            # Group split + train-only HeteroData 재빌드 작업과 묶어 진행 예정.
            mp_edge_dict[et] = data[et].edge_index

    x_dict = {k: data[k].x for k in ["skill", "job", "company"]}

    best_val_loss = float("inf")
    best_state = None          # D3: None 방지 — 아래서 반드시 초기화
    no_improve = 0

    for epoch in range(1, epochs + 1):
        # ── Train ──────────────────────────────────────────────────────
        model.train()
        predictor.train()
        optimizer.zero_grad()

        h = model(x_dict, mp_edge_dict)  # L1: train-only graph
        job_emb   = h["job"]
        skill_emb = h["skill"]

        pos_job_e   = job_emb[torch.tensor(train_j, device=device)]
        pos_skill_e = skill_emb[torch.tensor(train_s, device=device)]
        pos_scores  = predictor(pos_job_e, pos_skill_e)

        neg_jobs, neg_skills = _sample_negatives(train_j, train_s, job_categories, n_skills)
        neg_job_e   = job_emb[torch.tensor(neg_jobs, device=device)]
        neg_skill_e = skill_emb[torch.tensor(neg_skills, device=device)]
        neg_scores  = predictor(neg_job_e, neg_skill_e)

        scores = torch.cat([pos_scores, neg_scores])
        labels = torch.cat([
            torch.ones(len(pos_scores),  device=device),
            torch.zeros(len(neg_scores), device=device),
        ])
        train_loss = F.binary_cross_entropy_with_logits(scores, labels)
        train_loss.backward()
        optimizer.step()

        # ── Val ────────────────────────────────────────────────────────
        # val 엣지 0개일 때 train loss를 val proxy로 사용 (가드는 위에서 경고 처리)
        if not val_j:
            val_loss = float(train_loss.item())
        else:
            model.eval()
            predictor.eval()
            with torch.no_grad():
                # L1: val forward도 train-only mp_edge_dict 사용 — val edge를 모델이 못 보게
                h_val = model(x_dict, mp_edge_dict)
                v_job_e   = h_val["job"][torch.tensor(val_j, device=device)]
                v_skill_e = h_val["skill"][torch.tensor(val_s, device=device)]
                v_pos     = predictor(v_job_e, v_skill_e)

                vn_jobs, vn_skills = _sample_negatives(val_j, val_s, job_categories, n_skills)
                if not vn_jobs:
                    # negative sampling 실패 시 train loss를 fallback으로 사용
                    val_loss = float(train_loss.item())
                else:
                    v_neg_e_j = h_val["job"][torch.tensor(vn_jobs, device=device)]
                    v_neg_e_s = h_val["skill"][torch.tensor(vn_skills, device=device)]
                    v_neg     = predictor(v_neg_e_j, v_neg_e_s)

                    v_scores = torch.cat([v_pos, v_neg])
                    v_labels = torch.cat([
                        torch.ones(len(v_pos),  device=device),
                        torch.zeros(len(v_neg), device=device),
                    ])
                    val_loss = F.binary_cross_entropy_with_logits(v_scores, v_labels).item()

        # E4: val loss 기준 best 저장
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            best_state = {
                "model":     {k: v.cpu().clone() for k, v in model.state_dict().items()},
                "predictor": {k: v.cpu().clone() for k, v in predictor.state_dict().items()},
            }
            no_improve = 0
        else:
            no_improve += 1

        if epoch % 20 == 0 or epoch == 1:
            logger.info(
                f"  Epoch {epoch:3d}/{epochs} | "
                f"train={train_loss.item():.4f} | val={val_loss:.4f} | "
                f"best_val={best_val_loss:.4f} | no_improve={no_improve}"
            )

        # D3: early stopping
        if no_improve >= patience:
            logger.info(f"Early stopping at epoch {epoch} (patience={patience})")
            break

    # D3: best_state None 방지 — 극단적으로 epoch=0이거나 모든 val이 inf인 경우
    if best_state is None:
        logger.warning("best_state가 None — 마지막 state로 fallback")
        best_state = {
            "model":     {k: v.cpu().clone() for k, v in model.state_dict().items()},
            "predictor": {k: v.cpu().clone() for k, v in predictor.state_dict().items()},
        }

    logger.info(f"학습 완료: best_val_loss={best_val_loss:.4f}")

    # best weights 복원
    model.load_state_dict(best_state["model"])
    model.eval()

    # C4 수정: train_mp 정보(edge_dict)를 후속 save_artifacts 가 사용할 수 있게 반환
    return model, best_state, mp_edge_dict


def save_artifacts(
    model: JobFitGNN,
    best_state: dict,
    data: HeteroData,
    node_id_map: dict,
    train_mp_edge_dict: dict | None = None,
) -> None:
    """
    산출물 저장:
      - embeddings.npy / skill_embeddings_trained.npy : 서빙용 (전체 그래프 forward)
      - embeddings_train_only.npy / skill_embeddings_train_only.npy : 평가용 (C4 차단)

    C4 수정: train_mp_edge_dict 가 주어지면 train-only 그래프로 별도 forward 하여
    "평가용 임베딩" 을 분리 저장. evaluator 가 이 파일을 사용하면 학습 시 본 val edge 가
    재유입되는 leakage 가 차단된다.
    """
    # weights.pt
    torch.save(best_state, MODELS_DIR / "weights.pt")

    # ── 서빙용 임베딩 (전체 그래프 — 모든 정보 활용) ────────────────────────
    model.eval()
    x_dict = {k: data[k].x for k in ["skill", "job", "company"]}
    with torch.no_grad():
        h_serve = model(
            x_dict,
            {et: data[et].edge_index for et in data.edge_types},
        )
    job_embeddings           = h_serve["job"].cpu().numpy()
    skill_embeddings_trained = h_serve["skill"].cpu().numpy()
    np.save(MODELS_DIR / "embeddings.npy",               job_embeddings)
    np.save(MODELS_DIR / "skill_embeddings_trained.npy", skill_embeddings_trained)

    # ── C4: 평가용 임베딩 (train-only — val leakage 차단) ─────────────────
    if train_mp_edge_dict is not None:
        with torch.no_grad():
            h_eval = model(x_dict, train_mp_edge_dict)
        np.save(MODELS_DIR / "embeddings_train_only.npy",       h_eval["job"].cpu().numpy())
        np.save(MODELS_DIR / "skill_embeddings_train_only.npy", h_eval["skill"].cpu().numpy())
        logger.info(
            "C4: train-only 평가용 임베딩 별도 저장 — embeddings_train_only.npy / skill_embeddings_train_only.npy"
        )
    else:
        logger.warning(
            "C4: train_mp_edge_dict 없음 → 평가용 임베딩 미생성. "
            "evaluator가 서빙용 embeddings.npy 사용 시 학습-평가 누수 발생 위험."
        )

    # node_id_map.pkl
    with open(MODELS_DIR / "node_id_map.pkl", "wb") as f:
        pickle.dump(node_id_map, f)

    logger.info(
        f"산출물 저장 완료: "
        f"embeddings.npy={job_embeddings.shape}, "
        f"skill_embeddings_trained.npy={skill_embeddings_trained.shape}"
    )
