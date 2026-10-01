"""
ModelMeta — 학습 산출물의 단일 진실원(single source of truth).

학습 시 차원/노드수/canonical_skills hash를 같이 저장하고, API 부팅 시 검증.
한국어 alias 추가, canonical_skills append, 차원 변경 등으로 산출물 간
불일치가 발생하면 명시적 에러로 차단한다.

mock=True 이면 trained=False — 추천 품질 보장 안 됨을 /health에 노출.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class ModelMeta:
    version: str
    n_skills: int
    n_jobs: int
    skill_dim: int = 384
    job_dim: int = 128
    company_dim: int = 41
    output_dim: int = 128
    canonical_skills_hash: str = ""
    sources: list[str] = field(default_factory=lambda: ["kaggle"])
    trained: bool = False
    created_at: str = ""

    # ── 직렬화 ────────────────────────────────────────────────────────────
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)
        logger.info(f"ModelMeta 저장: {path} (trained={self.trained})")

    @classmethod
    def load(cls, path: Path) -> "ModelMeta":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return cls(**data)

    # ── 검증 ──────────────────────────────────────────────────────────────
    def validate(
        self,
        *,
        canonical_skills_path: Optional[Path] = None,
        n_skills_actual: Optional[int] = None,
        n_jobs_actual: Optional[int] = None,
        strict: bool = False,
    ) -> list[str]:
        """
        불일치 목록 반환. strict=True 면 빈 리스트 외에는 RuntimeError.
        보통 부팅 시점에 warning으로 로그하고, 명백한 모순(차원 mismatch)만 strict.
        """
        issues: list[str] = []

        if canonical_skills_path and canonical_skills_path.exists():
            expected = _file_sha256(canonical_skills_path)
            if self.canonical_skills_hash and expected != self.canonical_skills_hash:
                issues.append(
                    f"canonical_skills hash mismatch: meta={self.canonical_skills_hash[:8]}.. "
                    f"file={expected[:8]}.. → Phase 4 재학습 또는 meta 재생성 필요"
                )

        if n_skills_actual is not None and n_skills_actual != self.n_skills:
            issues.append(
                f"n_skills mismatch: meta={self.n_skills}, actual={n_skills_actual}"
            )

        if n_jobs_actual is not None and n_jobs_actual != self.n_jobs:
            issues.append(
                f"n_jobs mismatch: meta={self.n_jobs}, actual={n_jobs_actual}"
            )

        if strict and issues:
            raise RuntimeError("ModelMeta validation failed: " + "; ".join(issues))
        return issues

    # ── 생성 헬퍼 ─────────────────────────────────────────────────────────
    @classmethod
    def build(
        cls,
        *,
        version: str,
        canonical_skills_path: Path,
        n_jobs: int,
        skill_dim: int = 384,
        job_dim: int = 128,
        company_dim: int = 41,
        output_dim: int = 128,
        sources: Optional[list[str]] = None,
        trained: bool = False,
    ) -> "ModelMeta":
        with open(canonical_skills_path, encoding="utf-8") as f:
            n_skills = len(json.load(f))
        return cls(
            version=version,
            n_skills=n_skills,
            n_jobs=n_jobs,
            skill_dim=skill_dim,
            job_dim=job_dim,
            company_dim=company_dim,
            output_dim=output_dim,
            canonical_skills_hash=_file_sha256(canonical_skills_path),
            sources=sources or ["kaggle"],
            trained=trained,
            created_at=datetime.now().isoformat(timespec="seconds"),
        )


def default_meta_path(models_dir: Path) -> Path:
    return models_dir / "model_meta.json"
