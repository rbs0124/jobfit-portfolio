"""
프로젝트 루트·경로·환경변수 중앙 로드.
데이터셋 파일 경로·GNN 경로·Cold Start 임계값 등을 .env / config에서 일관되게 읽는다.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _resolve_path(value: str | Path) -> Path:
    p = Path(value)
    return p if p.is_absolute() else PROJECT_ROOT / p


@lru_cache
def load_paths_config() -> dict:
    cfg_path = PROJECT_ROOT / "config" / "paths.json"
    if not cfg_path.exists():
        return {
            "raw_data_path": PROJECT_ROOT / "data/raw/jobs.xlsx",
            "processed_dir": PROJECT_ROOT / "data/processed",
            "models_dir": PROJECT_ROOT / "models",
            "logs_dir": PROJECT_ROOT / "logs",
            "dataset_schema_path": PROJECT_ROOT / "config/dataset_schema.json",
        }
    with open(cfg_path, encoding="utf-8") as f:
        raw = json.load(f)
    return {
        "raw_data_path": _resolve_path(raw.get("raw_data_path", "data/raw/jobs.xlsx")),
        "processed_dir": _resolve_path(raw.get("processed_dir", "data/processed")),
        "models_dir": _resolve_path(raw.get("models_dir", "models")),
        "logs_dir": _resolve_path(raw.get("logs_dir", "logs")),
        "dataset_schema_path": _resolve_path(
            raw.get("dataset_schema_path", "config/dataset_schema.json")
        ),
    }


def get_raw_data_path() -> Path:
    override = os.getenv("JOBFIT_RAW_DATA_PATH", "").strip()
    if override:
        return _resolve_path(override)
    return load_paths_config()["raw_data_path"]


def get_processed_dir() -> Path:
    override = os.getenv("JOBFIT_PROCESSED_DIR", "").strip()
    if override:
        return _resolve_path(override)
    return load_paths_config()["processed_dir"]


def get_models_dir() -> Path:
    override = os.getenv("JOBFIT_MODELS_DIR", "").strip()
    if override:
        return _resolve_path(override)
    return load_paths_config()["models_dir"]


def get_gnn_artifact_paths() -> dict[str, Path]:
    models = get_models_dir()
    return {
        "weights": _resolve_path(os.getenv("GNN_WEIGHTS_PATH", str(models / "weights.pt"))),
        "embeddings": _resolve_path(
            os.getenv("GNN_EMBEDDINGS_PATH", str(models / "embeddings.npy"))
        ),
        "skill_embeddings": _resolve_path(
            os.getenv("GNN_SKILL_EMBEDDINGS_PATH", str(models / "skill_embeddings_trained.npy"))
        ),
        "node_id_map": _resolve_path(os.getenv("GNN_NODE_MAP_PATH", str(models / "node_id_map.pkl"))),
        "model_config": PROJECT_ROOT / "config" / "model_config.json",
    }


def get_cold_start_min_skills() -> int:
    env_val = os.getenv("COLD_START_SKILL_MIN", "").strip()
    if env_val:
        try:
            return max(1, int(env_val))
        except ValueError:
            pass
    cfg_path = PROJECT_ROOT / "config" / "model_config.json"
    if cfg_path.exists():
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
        return int(cfg.get("cold_start_min_skills", 5))
    return 5


def get_skill_similarity_threshold() -> float:
    env_val = os.getenv("SKILL_SIMILARITY_THRESHOLD", "").strip()
    if env_val:
        try:
            return float(env_val)
        except ValueError:
            pass
    return 0.85


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")
