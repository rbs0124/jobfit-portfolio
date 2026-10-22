"""
Real Pool — 학습 도메인 밖의 실공고 풀.

설계:
  - 학습: Kaggle 25만건으로 GNN/임베딩 학습 → skill embedding 공간 고정
  - 서빙: 한국 실공고(국내 채용 사이트) 수백~수천건을 별도 풀로 보관
  - 추천 시 학습된 skill embedding으로 user/공고 모두 mean-pool → cosine top-K

학습 풀과 분리한 이유:
  1. 실공고가 학습 데이터에 없으니 node_id_map에 인덱스가 없음 (transductive 한계)
  2. 새 공고 들어와도 재학습 없이 즉시 추천 가능 (inductive 추론)
  3. 한국 실데이터 크롤링 규모를 학생 졸업작품 수준으로 유지 가능

파일 형식: data/real_pool/*.json
  각 항목: { "job_id", "title", "company", "skills"(원본), "source", "url", ... }

스킬 정규화는 부팅 시 1회 수행 → 결과는 메모리 캐시.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from src.common.project_config import PROJECT_ROOT

logger = logging.getLogger(__name__)

REAL_POOL_DIR = PROJECT_ROOT / "data" / "real_pool"


@dataclass
class RealJob:
    """실공고 한 건. 학습 인덱스(node_id)는 없음, 임베딩만 즉석 계산."""
    job_id: str
    title: str
    company: str
    source: str           # "wanted" | "saramin" | "manual" | ...
    url: str = ""
    raw_skills: list[str] = field(default_factory=list)
    canonical_skills: list[str] = field(default_factory=list)
    description: str = ""
    location: str = ""
    salary_range: str = ""
    collected_at: str = ""
    # 임베딩은 store에 별도 ndarray로 보관 (이 dataclass엔 인덱스만)


class RealPoolStore:
    """
    실공고 풀 + 임베딩 캐시.
    부팅 시 build(skill_embeddings_trained, skill_idx_map) 호출하면
    모든 공고에 대해 mean-pool 임베딩을 미리 계산해둠.
    """

    def __init__(self):
        self.jobs: list[RealJob] = []
        self.embeddings: Optional[np.ndarray] = None  # (N, output_dim)
        self.ready: bool = False

    # ── 디스크에서 raw 공고 로드 ─────────────────────────────────────────
    def _read_raw(self) -> list[dict]:
        if not REAL_POOL_DIR.exists():
            return []
        records: list[dict] = []
        for f in REAL_POOL_DIR.glob("*.json"):
            try:
                with open(f, encoding="utf-8") as fp:
                    data = json.load(fp)
                if isinstance(data, list):
                    records.extend(data)
                elif isinstance(data, dict) and "jobs" in data:
                    records.extend(data["jobs"])
            except Exception as e:
                logger.warning(f"real_pool 파일 로드 실패 {f}: {e}")
        return records

    # ── 빌드 ──────────────────────────────────────────────────────────────
    def build(
        self,
        skill_embeddings_trained: np.ndarray,
        skill_to_idx: dict[str, int],
        normalizer=None,
    ) -> None:
        """
        디스크에서 raw 로드 → 스킬 정규화 → mean-pool 임베딩 계산.
        skill_embeddings_trained: (n_canonical, output_dim) — Phase4 산출물
        skill_to_idx:             canonical skill name → row index
        normalizer:               SkillNormalizer 인스턴스 (없으면 raw skill 그대로 매칭)
        """
        raw = self._read_raw()
        if not raw:
            logger.info("real_pool: 공고 파일 없음 — 비활성화")
            return

        out_dim = skill_embeddings_trained.shape[1]
        jobs: list[RealJob] = []
        embs: list[np.ndarray] = []

        # E15: 드롭 원인별 통계
        drop_no_skills = 0
        drop_no_vocab  = 0

        for rec in raw:
            raw_skills = rec.get("skills") or rec.get("skill_tags") or []
            if isinstance(raw_skills, str):
                raw_skills = [s.strip() for s in raw_skills.split(",") if s.strip()]

            if not raw_skills:
                drop_no_skills += 1
                continue

            # 정규화 (있으면 사용, 없으면 raw 그대로 — 학습 어휘에 있는 것만 매칭됨)
            if normalizer is not None:
                canon = normalizer.normalize_skill_list(raw_skills)
            else:
                canon = [s for s in raw_skills if s in skill_to_idx]

            # 학습 어휘에 있는 것만 임베딩 풀에 기여
            idxs = [skill_to_idx[s] for s in canon if s in skill_to_idx]
            if not idxs:
                drop_no_vocab += 1
                continue

            vec = skill_embeddings_trained[idxs].mean(axis=0)
            n = np.linalg.norm(vec)
            if n > 0:
                vec = vec / n

            jobs.append(RealJob(
                job_id=str(rec.get("job_id") or rec.get("id") or f"real_{len(jobs)}"),
                title=str(rec.get("title") or rec.get("position") or ""),
                company=str(rec.get("company") or rec.get("company_name") or ""),
                source=str(rec.get("source") or "unknown"),
                url=str(rec.get("url") or ""),
                raw_skills=list(raw_skills),
                canonical_skills=list(canon),
                description=str(rec.get("description") or "")[:1000],
                location=str(rec.get("location") or ""),
                salary_range=str(rec.get("salary_range") or ""),
                collected_at=str(rec.get("collected_at") or ""),
            ))
            embs.append(vec.astype(np.float32))

        # E15: 드롭 통계 로그
        total = len(raw)
        kept  = len(jobs)
        logger.info(
            f"real_pool 빌드: 원본={total}, 채택={kept}, "
            f"드롭(스킬없음={drop_no_skills}, 어휘미매칭={drop_no_vocab})"
        )
        if drop_no_vocab > total * 0.5:
            logger.warning(
                f"어휘 미매칭 드롭이 {drop_no_vocab}/{total}건으로 50%+ — "
                "SkillNormalizer 어휘와 실공고 스킬 표기 불일치 의심. "
                "skill_aliases.json 보강 또는 Phase 1 재실행 검토 필요."
            )

        if not jobs:
            logger.warning("real_pool: 정규화 후 매칭 가능한 공고 0개")
            return

        self.jobs = jobs
        self.embeddings = np.stack(embs)  # (N, output_dim)
        self.ready = True
        logger.info(
            f"real_pool 빌드 완료: {len(jobs)}건, embedding shape={self.embeddings.shape}"
        )

    # ── 추천 ──────────────────────────────────────────────────────────────
    def search(self, user_emb: np.ndarray, top_k: int = 10) -> list[tuple[RealJob, float]]:
        """user_emb (output_dim,) cosine top-K."""
        if not self.ready or self.embeddings is None:
            return []
        u = user_emb / (np.linalg.norm(user_emb) + 1e-9)
        sims = self.embeddings @ u
        order = np.argsort(-sims)[:top_k]
        return [(self.jobs[i], float(sims[i])) for i in order]


# 싱글톤 — deps.py에서 부팅 시 build 호출
real_pool_store = RealPoolStore()


def get_real_pool_store() -> RealPoolStore:
    return real_pool_store
