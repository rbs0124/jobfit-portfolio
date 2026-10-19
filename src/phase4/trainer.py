"""
Phase 4: GNN 학습
- Link Prediction: REQUIRES(+PREFERS) 엣지를 positive, cross-category(+same-category) 샘플을 negative
- train/val 분리 (기본 group split) → 모델 선택
- 산출물: weights.pt, embeddings*.npy, node_id_map.pkl, split_info.json, training_log.json

v0.2 변경점
  - 시드 고정 (random / numpy / torch). 단, CUDA 의 PyG scatter 연산은 비결정적이라 GPU 에선
    비트 단위 재현 불가 → 최종 수치는 시드 여러 개 평균±표준편차로 보고할 것.
  - 검증 negative 를 학습 전에 1회만 샘플링해 고정 (기존: 매 epoch 시드 없이 새로 뽑아 val loss 가
    노이즈로 흔들리고 조기종료가 노이즈에 반응).
  - predictor 선택: "cosine"(기본, 서빙 cosine 검색과 일치) | "mlp"(v0.1 G1)
  - select_by: "val_loss"(기본, patience 조기종료) | "last"(조기종료 없이 마지막 epoch 저장 — 붕괴 진단용)
  - 붕괴 지표(job 평균 방향 길이, skill 평균 쌍 코사인)를 주기적으로 기록 → training_log.json
  - split_info.json 저장 (검증 그룹 공고 목록 → run_eval.py --query-scope val)
  - 저장 경로: 상대경로 "models" → project_config.get_models_dir() (서빙이 읽는 경로와 일치)
"""

from __future__ import annotations

import json
import logging
import pickle
import random
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch_geometric.data import HeteroData

from src.common.project_config import get_models_dir
from src.phase4.model import JobFitGNN, make_predictor

logger = logging.getLogger(__name__)

MODELS_DIR: Path = get_models_dir()
MODELS_DIR.mkdir(parents=True, exist_ok=True)


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _sample_negatives(
    pos_job_idx: list[int],
    pos_skill_idx: list[int],
    job_categories: list[str],
    n_skills: int,
    neg_ratio: int = 1,
    hard_ratio: float = 0.3,
    rng: random.Random | None = None,
    forbidden: set | None = None,
    job_pool: set | None = None,
) -> tuple[list[int], list[int]]:
    """
    Negative Sampling.
    - Cross-category negative: 다른 직군 Job 의 Skill → False Negative 감소
    - Same-category hard negative (hard_ratio 비율)
    forbidden: positive 로 취급할 (job, skill) 쌍 전체 (val positive 를 train negative 로 쓰지 않게)
    job_pool : negative 의 job 을 이 집합에서만 뽑음. train negative 는 train job 에서만,
               val negative 는 val job 에서만 → val job 의 '나머지 스킬'을 학습이 밀어내 정답이
               상대적으로 부각되는 라벨 누수 차단 (v0.2 리뷰 반영)
    """
    rng = rng or random
    pos_set = set(zip(pos_job_idx, pos_skill_idx))
    if forbidden:
        pos_set |= forbidden
    n_jobs = len(job_categories)

    cat_to_jobs: dict[str, list[int]] = {}
    for i, cat in enumerate(job_categories):
        if job_pool is None or i in job_pool:
            cat_to_jobs.setdefault(cat, []).append(i)
    if not cat_to_jobs:
        return [], []
    pool_list = sorted(job_pool) if job_pool is not None else None
    cats = list(cat_to_jobs.keys())

    neg_jobs, neg_skills = [], []
    attempts = 0
    target = len(pos_job_idx) * neg_ratio
    hard_target = int(target * hard_ratio)

    while len(neg_jobs) < target and attempts < target * 15:
        attempts += 1
        j_pos = rng.choice(pos_job_idx)
        cat_pos = job_categories[j_pos]
        use_hard = len(neg_jobs) < hard_target and len(cat_to_jobs.get(cat_pos, [])) > 1

        if use_hard:
            j_neg = rng.choice(cat_to_jobs[cat_pos])
        else:
            other_cats = [c for c in cats if c != cat_pos]
            if not other_cats:
                j_neg = rng.choice(pool_list) if pool_list else rng.randint(0, n_jobs - 1)
            else:
                j_neg = rng.choice(cat_to_jobs[rng.choice(other_cats)])

        s_neg = rng.randint(0, n_skills - 1)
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
    """legacy random pair split (v0.1 / G4 재현용 — template leakage 있음)."""
    rng = random.Random(seed)
    pairs = list(zip(pos_job_idx, pos_skill_idx))
    rng.shuffle(pairs)
    split = int(len(pairs) * (1 - val_ratio))
    train_pairs, val_pairs = pairs[:split], pairs[split:]
    return ([p[0] for p in train_pairs], [p[1] for p in train_pairs]), \
           ([p[0] for p in val_pairs], [p[1] for p in val_pairs])


def _set_infonce_loss(
    h_skill: torch.Tensor, job_skills: list[list[int]], job_groups: list, rng: random.Random,
    batch: int, tau: float, device, job_h: torch.Tensor | None = None,
) -> torch.Tensor | None:
    """
    job_h 가 주어지면 (2026-10-08 B) 짝을 'B 평균' 대신 그 공고 노드의 GNN 임베딩으로 → 검색 시 공고 쪽 표현이
    메시지 전달(스킬·회사·직무명 이웃)을 직접 거치게 됨 (baselines.retrieve_v4_pure 형태).
    (2026-10-07 2단계) 집합 수준 InfoNCE: 한 공고의 스킬을 겹치지 않게 둘로 나눠 (A, B) 각각 mean-pool →
    A 의 평균이 같은 공고의 B 평균을 배치 내 다른 공고들보다 가깝게. 서빙(사용자 스킬 평균 ↔ 공고 스킬 평균)과 같은 형태.
    job_skills 는 train 엣지만으로 만든 목록 (R4). 같은 그룹 공고는 배치에 하나만 넣어 템플릿 중복 false negative 를 줄임.
    """
    cand = [j for j, s in enumerate(job_skills) if len(s) >= 2]
    rng.shuffle(cand)
    picked, seen = [], set()
    for j in cand:
        g = job_groups[j] if job_groups else j
        if g not in seen:
            seen.add(g); picked.append(j)
            if len(picked) >= batch:
                break
    if len(picked) < 2:
        return None
    unit = F.normalize(h_skill, dim=-1)
    rows_a, rows_b, idx_a, idx_b = [], [], [], []
    for r, j in enumerate(picked):
        s = list(job_skills[j]); rng.shuffle(s)
        k = len(s) // 2
        idx_a += s[:k]; rows_a += [r] * k
        idx_b += s[k:]; rows_b += [r] * (len(s) - k)

    def _pool(idx, rows):
        out = torch.zeros(len(picked), unit.shape[1], device=device)
        out.index_add_(0, torch.tensor(rows, device=device), unit[torch.tensor(idx, device=device)])
        return F.normalize(out, dim=-1)

    a = _pool(idx_a, rows_a)
    b = F.normalize(job_h[torch.tensor(picked, device=device)], dim=-1) if job_h is not None else _pool(idx_b, rows_b)
    logits = a @ b.T / tau
    target = torch.arange(len(picked), device=device)
    return 0.5 * (F.cross_entropy(logits, target) + F.cross_entropy(logits.T, target))


def _sbert_preserve_loss(h_skill: torch.Tensor, sbert: torch.Tensor, n_pairs: int, gen: torch.Generator) -> torch.Tensor:
    """(2026-10-07 2단계) 무작위 스킬 쌍의 cos 가 SBERT 공간의 cos 에서 벗어나지 않게 (MSE)."""
    n = h_skill.shape[0]
    i = torch.randint(0, n, (n_pairs,), generator=gen).to(h_skill.device)
    j = torch.randint(0, n, (n_pairs,), generator=gen).to(h_skill.device)
    cos_h = F.cosine_similarity(h_skill[i], h_skill[j], dim=-1)
    cos_s = F.cosine_similarity(sbert[i], sbert[j], dim=-1)
    return F.mse_loss(cos_h, cos_s)


@torch.no_grad()
def collapse_metrics(h: dict) -> dict:
    """
    붕괴 진단:
      job_mean_dir_len : 정규화한 job 임베딩 평균 벡터의 길이 (1 이면 전부 같은 방향 = 완전 붕괴)
      skill_mean_cos   : skill 임베딩 쌍별 평균 코사인 (대각선 제외) — O(n·d) 계산
    """
    out = {}
    job = F.normalize(h["job"].float(), dim=-1)
    out["job_mean_dir_len"] = float(job.mean(0).norm())
    sk = F.normalize(h["skill"].float(), dim=-1)
    n = sk.shape[0]
    if n > 1:
        s = sk.sum(0)
        out["skill_mean_cos"] = float((s.dot(s) - n) / (n * (n - 1)))
    return out


def train(
    data: HeteroData,
    node_id_map: dict,
    epochs: int = 100,
    lr: float = 1e-3,
    hidden_dim: int = 256,
    output_dim: int = 128,
    device_str: str = "cpu",
    patience: int = 10,
    val_ratio: float = 0.2,
    use_group_split: bool = True,
    predictor_kind: str = "cosine",
    select_by: str = "val_loss",       # "val_loss" | "last"
    seed: int = 42,
    tau: float = 0.1,
    log_every: int = 10,
    residual: bool = False,
    aggr: str = "sum",
    infonce_weight: float = 0.0,       # 2026-10-07 2단계: 집합 InfoNCE 가중치 (0 = 끔, 기존 동작)
    sbert_reg_weight: float = 0.0,     # 2026-10-07 2단계: SBERT cos 보존 정규화 가중치 (0 = 끔)
    infonce_batch: int = 1024,
    job_nce_weight: float = 0.0,       # 2026-10-08 B: 스킬 부분집합 평균 ↔ 공고 노드 임베딩 InfoNCE (0 = 끔)
    message_passing: bool = True,      # 2026-10-08 ablation: False = skip 경로만 (그래프 이웃 미사용)
) -> tuple[JobFitGNN, dict, dict]:
    # 반환: (model, best_state, mp_edge_dict_train_only)
    if select_by not in ("val_loss", "last"):
        raise ValueError(f"select_by={select_by}")
    set_seed(seed)

    device = torch.device(device_str)
    data = data.to(device)

    skill_dim = data["skill"].x.shape[1]
    job_dim = data["job"].x.shape[1]
    company_dim = data["company"].x.shape[1]

    model = JobFitGNN(skill_dim, job_dim, company_dim, hidden_dim, output_dim, residual=residual, aggr=aggr,
                      message_passing=message_passing).to(device)
    predictor = make_predictor(predictor_kind, output_dim, tau=tau).to(device)
    params = list(model.parameters()) + list(predictor.parameters())
    optimizer = torch.optim.Adam(params, lr=lr)

    edge_idx = data["job", "requires", "skill"].edge_index
    all_job_idx = edge_idx[0].tolist()
    all_skill_idx = edge_idx[1].tolist()

    split_meta: dict = {"split": "group" if use_group_split else "random_pair"}
    if use_group_split:
        from src.phase4.splitter import stratified_group_split
        job_groups = node_id_map.get("job_groups")
        job_categories = node_id_map.get("job_categories")
        if not job_groups or not job_categories:
            raise RuntimeError("use_group_split=True 인데 node_id_map 에 job_groups/job_categories 없음.")
        sp = stratified_group_split(
            all_job_idx, all_skill_idx, job_groups, job_categories,
            val_ratio=val_ratio, seed=seed,
        )
        train_j = [all_job_idx[i] for i in sp.train_idx]
        train_s = [all_skill_idx[i] for i in sp.train_idx]
        val_j = [all_job_idx[i] for i in sp.val_idx]
        val_s = [all_skill_idx[i] for i in sp.val_idx]
        split_meta.update({
            "group_mode": node_id_map.get("group_mode"),
            "n_groups_train": sp.n_groups_train, "n_groups_val": sp.n_groups_val,
        })
        logger.info(f"Group split: train_groups={sp.n_groups_train}, val_groups={sp.n_groups_val}")
        val_share = len(val_j) / max(len(all_job_idx), 1)
        split_meta["val_edge_share"] = round(val_share, 4)
        if not 0.1 <= val_share <= 0.35:
            logger.warning(f"검증 엣지 비율 {val_share:.1%} — 큰 그룹 하나가 한쪽으로 몰린 분할. group mode 확인 필요")
        if sp.n_groups_val < 10:
            logger.warning(
                f"검증 그룹 {sp.n_groups_val}개 — 모델 선택/일반화 지표 신뢰 불가 수준 (데이터 다양성 부족)"
            )
    else:
        (train_j, train_s), (val_j, val_s) = _split_edges(all_job_idx, all_skill_idx, val_ratio, seed=seed)

    job_categories = node_id_map["job_categories"]
    n_skills = data["skill"].x.shape[0]

    if not train_j:
        raise RuntimeError(f"학습 엣지 0개 — Phase 2 적재 확인 필요. (전체 엣지={len(all_job_idx)})")
    if not val_j:
        logger.warning("val 엣지 0개 — val 검증을 train loss 로 대체.")

    logger.info(
        f"학습 시작: train={len(train_j)}, val={len(val_j)} 엣지, {epochs} epochs, "
        f"predictor={predictor_kind}, select_by={select_by}, patience={patience}, seed={seed}, device={device_str}"
    )

    # L1: message passing 은 train edge 만 사용
    train_req_idx = torch.tensor([train_j, train_s], dtype=torch.long, device=device)
    train_jobs_set, val_jobs_set = set(train_j), set(val_j)
    train_rev_idx = torch.tensor([train_s, train_j], dtype=torch.long, device=device)
    mp_edge_dict = {}
    for et in data.edge_types:
        if et == ("job", "requires", "skill"):
            mp_edge_dict[et] = train_req_idx
        elif et == ("skill", "rev_requires", "job"):
            mp_edge_dict[et] = train_rev_idx
        else:
            # [한계] CO_OCCURS/PREREQUISITE/HIRES 는 전체 데이터 기준으로 만들어져 val 정보가 일부 섞임 (A3)
            mp_edge_dict[et] = data[et].edge_index

    x_dict = {k: data[k].x for k in ["skill", "job", "company"]}
    t_train_j = torch.tensor(train_j, dtype=torch.long, device=device)
    t_train_s = torch.tensor(train_s, dtype=torch.long, device=device)

    # v0.2: 검증 negative 1회 고정 (train positive 와도 겹치지 않게)
    all_pos = set(zip(all_job_idx, all_skill_idx))
    if val_j:
        vn_jobs, vn_skills = _sample_negatives(
            val_j, val_s, job_categories, n_skills, rng=random.Random(seed + 1), forbidden=all_pos,
            job_pool=val_jobs_set if use_group_split else None,
        )
        t_val_j = torch.tensor(val_j, dtype=torch.long, device=device)
        t_val_s = torch.tensor(val_s, dtype=torch.long, device=device)
        t_vn_j = torch.tensor(vn_jobs, dtype=torch.long, device=device)
        t_vn_s = torch.tensor(vn_skills, dtype=torch.long, device=device)
    train_rng = random.Random(seed + 2)

    # 2단계 손실 준비 — train 엣지만 사용 (R4)
    train_job_skills: list[list[int]] = [[] for _ in range(len(job_categories))]
    for j, s in zip(train_j, train_s):
        train_job_skills[j].append(s)
    nce_rng = random.Random(seed + 3)
    reg_gen = torch.Generator().manual_seed(seed + 4)
    sbert_x = x_dict["skill"][:, :384]  # data_builder: skill 피처 앞 384 = SBERT

    best_val_loss = float("inf")
    best_state = None
    best_epoch = 0
    no_improve = 0
    history: list[dict] = []

    def _snapshot():
        return {
            "model": {k: v.detach().cpu().clone() for k, v in model.state_dict().items()},
            "predictor": {k: v.detach().cpu().clone() for k, v in predictor.state_dict().items()},
        }

    for epoch in range(1, epochs + 1):
        model.train(); predictor.train()
        optimizer.zero_grad()

        h = model(x_dict, mp_edge_dict)
        pos_scores = predictor(h["job"][t_train_j], h["skill"][t_train_s])
        neg_jobs, neg_skills = _sample_negatives(
            train_j, train_s, job_categories, n_skills, rng=train_rng, forbidden=all_pos,
            job_pool=train_jobs_set if use_group_split else None,
        )
        neg_scores = predictor(
            h["job"][torch.tensor(neg_jobs, dtype=torch.long, device=device)],
            h["skill"][torch.tensor(neg_skills, dtype=torch.long, device=device)],
        )
        scores = torch.cat([pos_scores, neg_scores])
        labels = torch.cat([torch.ones_like(pos_scores), torch.zeros_like(neg_scores)])
        train_loss = F.binary_cross_entropy_with_logits(scores, labels)
        rec_extra = {}
        if infonce_weight > 0:
            nce = _set_infonce_loss(h["skill"], train_job_skills, node_id_map.get("job_groups"), nce_rng,
                                    infonce_batch, tau, device)
            if nce is not None:
                train_loss = train_loss + infonce_weight * nce
                rec_extra["infonce"] = round(float(nce.item()), 5)
        if job_nce_weight > 0:
            jn = _set_infonce_loss(h["skill"], train_job_skills, node_id_map.get("job_groups"), nce_rng,
                                   infonce_batch, tau, device, job_h=h["job"])
            if jn is not None:
                train_loss = train_loss + job_nce_weight * jn
                rec_extra["job_nce"] = round(float(jn.item()), 5)
        if sbert_reg_weight > 0:
            reg = _sbert_preserve_loss(h["skill"], sbert_x, 8192, reg_gen)
            train_loss = train_loss + sbert_reg_weight * reg
            rec_extra["sbert_reg"] = round(float(reg.item()), 5)
        train_loss.backward()
        optimizer.step()

        model.eval(); predictor.eval()
        with torch.no_grad():
            h_val = model(x_dict, mp_edge_dict)
            if val_j and len(vn_jobs) > 0:
                v_pos = predictor(h_val["job"][t_val_j], h_val["skill"][t_val_s])
                v_neg = predictor(h_val["job"][t_vn_j], h_val["skill"][t_vn_s])
                v_scores = torch.cat([v_pos, v_neg])
                v_labels = torch.cat([torch.ones_like(v_pos), torch.zeros_like(v_neg)])
                val_loss = float(F.binary_cross_entropy_with_logits(v_scores, v_labels).item())
            else:
                val_loss = float(train_loss.item())

        rec = {"epoch": epoch, "train_loss": round(float(train_loss.item()), 5), "val_loss": round(val_loss, 5), **rec_extra}
        if epoch == 1 or epoch % log_every == 0 or epoch == epochs:
            rec.update({k: round(v, 5) for k, v in collapse_metrics(h_val).items()})
            logger.info(
                f"  Epoch {epoch:4d}/{epochs} | train={rec['train_loss']:.4f} | val={val_loss:.4f} | "
                f"job_dir_len={rec.get('job_mean_dir_len', float('nan')):.4f} | "
                f"skill_cos={rec.get('skill_mean_cos', float('nan')):.4f}"
            )
        history.append(rec)

        if select_by == "val_loss":
            if val_loss < best_val_loss:
                best_val_loss, best_epoch = val_loss, epoch
                best_state = _snapshot()
                no_improve = 0
            else:
                no_improve += 1
            if patience and no_improve >= patience:
                logger.info(f"Early stopping at epoch {epoch} (patience={patience}, best_epoch={best_epoch})")
                break

    if select_by == "last" or best_state is None:
        best_state = _snapshot()
        best_epoch = history[-1]["epoch"] if history else 0
        best_val_loss = history[-1]["val_loss"] if history else float("nan")

    logger.info(f"학습 완료: 선택 epoch={best_epoch} (select_by={select_by}), val_loss={best_val_loss:.4f}")
    if best_epoch <= 10 and select_by == "val_loss":
        logger.warning(
            f"선택된 모델이 epoch {best_epoch} — 사실상 미학습 상태일 가능성. "
            "그룹 분할에서 val loss 가 초반부터 오르면 --select-by last 로 붕괴 여부를 따로 확인할 것."
        )

    model.load_state_dict(best_state["model"])
    predictor.load_state_dict(best_state["predictor"])
    model.eval()

    idx_to_job = {v: k for k, v in node_id_map["job"].items()}
    best_state["train_info"] = {
        **split_meta,
        "seed": seed, "predictor": predictor_kind, "tau": tau, "select_by": select_by,
        "residual": residual, "aggr": aggr,
        "message_passing": message_passing,
        "infonce_weight": infonce_weight, "sbert_reg_weight": sbert_reg_weight, "infonce_batch": infonce_batch,
        "job_nce_weight": job_nce_weight,
        "gate": {k: float(v.detach().cpu()) for k, v in model.gate.items()} if residual else None,
        "epochs_requested": epochs, "epochs_run": len(history), "best_epoch": best_epoch,
        "best_val_loss": best_val_loss, "lr": lr, "patience": patience,
        "n_train_edges": len(train_j), "n_val_edges": len(val_j),
        # 검증 그룹 공고 목록은 group split 일 때만 의미 있음 (random pair split 은 거의 모든 공고가 val 에 걸림)
        "val_job_ids": sorted({idx_to_job[j] for j in val_jobs_set if j in idx_to_job}) if use_group_split else [],
        "history": history,
    }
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
      - embeddings_train_only.npy / skill_embeddings_train_only.npy : 평가용 (val 엣지 제외 그래프)
      - split_info.json / training_log.json (v0.2)
    """
    train_info = best_state.pop("train_info", None)
    torch.save(best_state, MODELS_DIR / "weights.pt")

    model.eval()
    x_dict = {k: data[k].x for k in ["skill", "job", "company"]}
    with torch.no_grad():
        h_serve = model(x_dict, {et: data[et].edge_index for et in data.edge_types})
    job_embeddings = h_serve["job"].cpu().numpy()
    skill_embeddings_trained = h_serve["skill"].cpu().numpy()
    np.save(MODELS_DIR / "embeddings.npy", job_embeddings)
    np.save(MODELS_DIR / "skill_embeddings_trained.npy", skill_embeddings_trained)

    if train_mp_edge_dict is not None:
        with torch.no_grad():
            h_eval = model(x_dict, train_mp_edge_dict)
        np.save(MODELS_DIR / "embeddings_train_only.npy", h_eval["job"].cpu().numpy())
        np.save(MODELS_DIR / "skill_embeddings_train_only.npy", h_eval["skill"].cpu().numpy())
        logger.info("평가용 train-only 임베딩 저장 — embeddings_train_only.npy / skill_embeddings_train_only.npy")
        final_collapse = collapse_metrics(h_eval)
    else:
        logger.warning("train_mp_edge_dict 없음 → 평가용 임베딩 미생성 (평가 시 누수 위험)")
        final_collapse = collapse_metrics(h_serve)

    with open(MODELS_DIR / "node_id_map.pkl", "wb") as f:
        pickle.dump(node_id_map, f)

    if train_info is not None:
        history = train_info.pop("history", [])
        split_info = {**train_info, "final_collapse_metrics": final_collapse}
        with open(MODELS_DIR / "split_info.json", "w", encoding="utf-8") as f:
            json.dump(split_info, f, ensure_ascii=False, indent=2)
        with open(MODELS_DIR / "training_log.json", "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=1)
        logger.info(
            f"split_info.json / training_log.json 저장 — 최종 붕괴 지표: {final_collapse} "
            "(job_mean_dir_len 1.0 에 가까우면 붕괴)"
        )

    logger.info(
        f"산출물 저장 완료 ({MODELS_DIR}): embeddings.npy={job_embeddings.shape}, "
        f"skill_embeddings_trained.npy={skill_embeddings_trained.shape}"
    )
