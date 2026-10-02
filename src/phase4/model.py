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
    ):
        super().__init__()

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
        }, aggr="sum")

        # Layer 2
        self.conv2 = HeteroConv({
            ("job",   "requires",     "skill"): SAGEConv(hidden_dim, output_dim),
            ("skill", "rev_requires", "job"):   SAGEConv(hidden_dim, output_dim),
            ("company", "hires",      "job"):   SAGEConv(hidden_dim, output_dim),
            ("skill", "co_occurs",    "skill"): SAGEConv(hidden_dim, output_dim),
            ("skill", "prerequisite", "skill"): SAGEConv(hidden_dim, output_dim),
        }, aggr="sum")

        self.output_dim = output_dim

    def forward(self, x_dict: dict, edge_index_dict: dict) -> dict:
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
