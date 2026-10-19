"""
Phase 4: GraphSAGE HeteroGNN 모델
아키텍처: HeteroConv + SAGEConv, hidden=256, output=128, ReLU, 2층

엣지 타입 (E1 수정):
  (job,  requires,      skill)   ← 핵심 학습 신호
  (skill, rev_requires,  job)    ← 역방향
  (company, hires,       job)    ← 기업-공고 관계
  (skill, co_occurs,    skill)   ← 공동 등장 (CO_OCCURS 무향 → 양방향 투영)
  (skill, prerequisite,  skill)  ← 선수 스킬 방향성 (PREREQUISITE, 존재 시)

엣지가 없으면 HeteroConv는 해당 타입을 자동 skip → 데이터 부재 시에도 안전.

Inductive: 신규 User 임베딩은 보유 스킬 임베딩의 mean-pool로 즉시 생성.
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch_geometric.nn import HeteroConv, SAGEConv


class JobFitGNN(nn.Module):
    def __init__(
        self,
        skill_dim: int,
        job_dim: int,
        company_dim: int,
        hidden_dim: int = 256,
        output_dim: int = 128,
        residual: bool = False,
        aggr: str = "sum",
        message_passing: bool = True,
    ):
        """
        residual (2026-10-07 실험, 기본 꺼짐): 출력 = skip(입력 피처) + gate · GNN 출력 (skill, job).
          입력 피처(skill = SBERT 384 + importance + cluster)를 선형 투영으로 그대로 보존하고, 그래프 메시지 전달 결과는
          gate(0 에서 시작하는 ReZero 방식 스칼라)만큼만 더한다 → 'SBERT 의미 정보 위에 그래프 정보를 더한다' 는
          원래 의도를 구조로 보장. 배경: 기존 구조는 입력 보존 경로가 없어 SBERT 대비 의미 정보 손실
          (results/COMPARISON_kaggle_vs_merged_20261006.md 10·11절).
        aggr: HeteroConv 관계별 출력 합산 방식 (기존 'sum'). 'mean' 은 관계 수에 따른 크기 차이를 줄임.
        message_passing=False (2026-10-08 ablation 전용, residual 필요): 출력 = skip(입력 피처) 만 — 그래프 이웃을 보지 않음.
          같은 학습 목표에서 메시지 전달의 기여를 분리하기 위함. 서빙(deps.py)은 이 모드를 로드하지 않는다.
        """
        super().__init__()
        if not message_passing and not residual:
            raise ValueError("message_passing=False 는 residual=True 일 때만 (skip 경로가 출력)")
        self.message_passing = message_passing
        self.residual = residual
        self.aggr = aggr

        # 입력 차원 정규화 (노드 타입별 → hidden_dim)
        self.skill_proj   = nn.Linear(skill_dim,   hidden_dim)
        self.job_proj     = nn.Linear(job_dim,     hidden_dim)
        self.company_proj = nn.Linear(company_dim, hidden_dim)

        # Layer 1 — CO_OCCURS/PREREQUISITE 포함
        self.conv1 = HeteroConv({
            ("job",   "requires",     "skill"): SAGEConv(hidden_dim, hidden_dim),
            ("skill", "rev_requires", "job"):   SAGEConv(hidden_dim, hidden_dim),
            ("company", "hires",      "job"):   SAGEConv(hidden_dim, hidden_dim),
            # E1: CO_OCCURS 무향 → 양방향으로 투영
            ("skill", "co_occurs",    "skill"): SAGEConv(hidden_dim, hidden_dim),
            # E1: PREREQUISITE 방향성 유지 (존재 시)
            ("skill", "prerequisite", "skill"): SAGEConv(hidden_dim, hidden_dim),
        }, aggr=aggr)

        # Layer 2
        self.conv2 = HeteroConv({
            ("job",   "requires",     "skill"): SAGEConv(hidden_dim, output_dim),
            ("skill", "rev_requires", "job"):   SAGEConv(hidden_dim, output_dim),
            ("company", "hires",      "job"):   SAGEConv(hidden_dim, output_dim),
            ("skill", "co_occurs",    "skill"): SAGEConv(hidden_dim, output_dim),
            ("skill", "prerequisite", "skill"): SAGEConv(hidden_dim, output_dim),
        }, aggr=aggr)

        self.output_dim = output_dim
        if residual:
            # company 는 어떤 엣지의 도착 타입도 아니라 GNN 출력이 없음 → skill/job 만
            self.skip = nn.ModuleDict({"skill": nn.Linear(skill_dim, output_dim), "job": nn.Linear(job_dim, output_dim)})
            self.gate = nn.ParameterDict({k: nn.Parameter(torch.zeros(1)) for k in ("skill", "job")})

    def forward(self, x_dict: dict, edge_index_dict: dict) -> dict:
        if not self.message_passing:
            return {k: self.skip[k](x_dict[k]) for k in ("skill", "job")}
        # 입력 투영
        h = {
            "skill":   F.relu(self.skill_proj(x_dict["skill"])),
            "job":     F.relu(self.job_proj(x_dict["job"])),
            "company": F.relu(self.company_proj(x_dict["company"])),
        }

        # Layer 1
        # edge_index_dict에 없는 엣지 타입은 HeteroConv가 자동 skip
        h1 = self.conv1(h, edge_index_dict)
        h = {k: F.relu(h1[k]) if h1.get(k) is not None else h[k] for k in h}

        # Layer 2
        h2 = self.conv2(h, edge_index_dict)
        h = {k: h2[k] if h2.get(k) is not None else h[k] for k in h}

        if self.residual:
            for k in ("skill", "job"):
                h[k] = self.skip[k](x_dict[k]) + self.gate[k] * h[k]
        return h

    def encode_user(self, skill_embeddings: torch.Tensor) -> torch.Tensor:
        """
        서빙 시 신규 User 임베딩 생성 (Inductive).

        [의도된 설계 — A2-2, A7-1 한계 명시]
        본 함수 본문은 단순 mean(dim=0). SAGEConv 의 mean aggregator 와 *정확히 동치는 아니다*:
            SAGEConv : h_u = σ(W_self · h_u^init + W_neigh · MEAN({h_s : s ∈ N(u)}))
            본 함수  : h_u = MEAN({h_s : s ∈ N(u)})    ← W_self, W_neigh, σ 없음

        그럼에도 mean 으로 둔 이유 (의도):
          1) User 노드를 학습 그래프에 포함시키면 신규 가입자(cold-start) 처리 불가
             → inductive setting 의 필연.
          2) skill_embeddings 가 이미 GraphSAGE output (학습 후 forward 1회 캐싱) 이므로
             W_neigh projection 효과가 부분적으로 포함됨.
          3) 매 요청마다 SAGEConv 1층 forward 호출은 추천 SLA(100ms) 위반 가능.

        한계 (논문에 명시 권장):
          - W_self·activation 누락으로 정확한 SAGEConv 통과 아님
          - User 노드를 학습 그래프에 포함 + InfoNCE alignment loss 도입은 REFACTORING_PROPOSAL Step 2
          - 실제 GNN forward 효과 검증은 학습 후 ablation 필요 (B2-4: BCE 가 cosine alignment 학습하는지)
        """
        if skill_embeddings.shape[0] == 0:
            return torch.zeros(self.output_dim)
        return skill_embeddings.mean(dim=0)


class CosinePredictor(nn.Module):
    """
    v0.2: cos(job, skill) / tau → logit.
    서빙/평가가 cosine 검색이므로 학습 목표를 cosine 정렬로 맞춤 (MLP 예측기는 cosine 정렬을 학습시키지 않음).
    학습 파라미터 없음 → state_dict 비어 있음 (weights.pt 호환 영향 없음).
    """
    def __init__(self, dim: int = 128, tau: float = 0.1):
        super().__init__()
        self.tau = tau

    def forward(self, job_emb: torch.Tensor, skill_emb: torch.Tensor) -> torch.Tensor:
        return F.cosine_similarity(job_emb, skill_emb, dim=-1) / self.tau


def make_predictor(kind: str, dim: int, tau: float = 0.1) -> nn.Module:
    kind = (kind or "cosine").lower()
    if kind == "mlp":
        return LinkPredictor(dim)
    if kind == "cosine":
        return CosinePredictor(dim, tau=tau)
    raise ValueError(f"predictor={kind} — mlp|cosine")


class LinkPredictor(nn.Module):
    """Job 임베딩 × Skill 임베딩 → 연결 확률 (학습 시에만 사용). v0.1 기본(G1). cosine 정렬은 학습 안 됨."""
    def __init__(self, dim: int):
        super().__init__()
        self.lin = nn.Sequential(
            nn.Linear(dim * 2, dim),
            nn.ReLU(),
            nn.Linear(dim, 1),
        )

    def forward(self, job_emb: torch.Tensor, skill_emb: torch.Tensor) -> torch.Tensor:
        return self.lin(torch.cat([job_emb, skill_emb], dim=-1)).squeeze(-1)
