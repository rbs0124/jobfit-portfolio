"""
D4: 전체 파이프라인 오케스트레이션 스크립트.

이전: phase1 → 2 → 3 → 2' → 4 를 각자 수동 실행. 2' 생략해도 4 가 silent 진행됨.
변경: 본 스크립트로 의존성 명시 + 각 phase 산출물 존재 검증 + 다음 phase 진입 차단.

실행:
    python run_all_phases.py                       # 전체 (--reset 포함)
    python run_all_phases.py --skip-phase4         # 모델 학습 제외
    python run_all_phases.py --mock-phase4         # mock 임베딩으로 빠른 데모
    python run_all_phases.py --no-phase2prime      # PREREQUISITE 없이 진행 (비권장)
"""

import argparse
import logging
import subprocess
import sys
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("orchestrator")

# 하드코딩 금지 — PROJECT_ROOT 기반 (다른 머신/CI 호환)
from src.common.project_config import get_processed_dir, get_models_dir
PROCESSED = get_processed_dir()
MODELS = get_models_dir()


def _check_phase1_outputs() -> None:
    required = [
        PROCESSED / "canonical_skills.json",
        PROCESSED / "skill_embeddings.npy",
        PROCESSED / "jobs_phase1.pkl",
    ]
    missing = [p for p in required if not p.exists()]
    if missing:
        raise RuntimeError(f"Phase 1 산출물 누락: {missing}")
    logger.info("✓ Phase 1 산출물 확인")


def _check_neo4j_basic() -> None:
    from src.api.deps import get_neo4j_driver
    driver = get_neo4j_driver()
    with driver.session() as s:
        n_skill = s.run("MATCH (s:Skill) RETURN count(s) AS n").single()["n"]
        n_job = s.run("MATCH (j:Job) RETURN count(j) AS n").single()["n"]
    if n_skill == 0 or n_job == 0:
        raise RuntimeError(f"Neo4j 비어있음: Skill={n_skill}, Job={n_job} — Phase 2 미실행")
    logger.info(f"✓ Phase 2 적재 확인: Skill={n_skill}, Job={n_job}")


def _check_phase3_outputs() -> None:
    from src.api.deps import get_neo4j_driver
    driver = get_neo4j_driver()
    with driver.session() as s:
        with_imp = s.run(
            # v0.2: Phase2 가 0.0 / -1 로 초기화하므로 IS NOT NULL 로는 미실행을 못 잡음
            "MATCH (s:Skill) WHERE s.importance_score > 0 RETURN count(s) AS n"
        ).single()["n"]
        with_cl = s.run(
            "MATCH (s:Skill) WHERE s.cluster_id >= 0 RETURN count(s) AS n"
        ).single()["n"]
    if with_imp == 0 or with_cl == 0:
        raise RuntimeError(
            f"Phase 3 미실행 추정: importance_score 보유={with_imp}, cluster_id={with_cl}"
        )
    logger.info(f"✓ Phase 3 확인: importance={with_imp}, cluster={with_cl}")


def _check_phase2prime_outputs() -> None:
    from src.api.deps import get_neo4j_driver
    driver = get_neo4j_driver()
    with driver.session() as s:
        n_pre = s.run("MATCH ()-[r:PREREQUISITE]->() RETURN count(r) AS n").single()["n"]
        n_cvec = s.run(
            "MATCH (c:Company) WHERE c.cluster_vec IS NOT NULL RETURN count(c) AS n"
        ).single()["n"]
    if n_pre == 0:
        logger.warning(f"⚠ Phase 2' 미실행 추정: PREREQUISITE={n_pre} — GNN의 prerequisite conv가 skip됨")
    else:
        logger.info(f"✓ Phase 2' 확인: PREREQUISITE={n_pre}, cluster_vec={n_cvec}")


def _run(cmd: list[str]) -> None:
    logger.info(f"$ {' '.join(cmd)}")
    res = subprocess.run(cmd)
    if res.returncode != 0:
        raise RuntimeError(f"명령 실패 (exit={res.returncode}): {cmd}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--reset", action="store_true", default=True, help="Phase 2 reset 적재")
    p.add_argument("--no-reset", dest="reset", action="store_false")
    p.add_argument("--skip-phase4", action="store_true", help="Phase 4 학습 생략")
    p.add_argument("--mock-phase4", action="store_true", help="Phase 4 mock(랜덤) 임베딩")
    p.add_argument("--no-phase2prime", action="store_true", help="Phase 2' 생략 (PREREQUISITE 없이)")
    p.add_argument("--epochs", type=int, default=100, help="Phase 4 epoch")
    p.add_argument("--sources", action="store_true", help="Phase 1 을 config/sources.json 다중 소스 모드로 (v0.2)")
    p.add_argument("--no-gemini", action="store_true", help="Phase 1 Gemini fallback 끔")
    p.add_argument("--phase4-args", default="", help='Phase 4 추가 인자 (예: "--select-by last --seed 43")')
    args = p.parse_args()

    py = sys.executable

    # ── Phase 1 ──────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("Phase 1: 데이터 정제 + SBERT 임베딩")
    cmd1 = [py, "run_phase1.py"]
    if args.sources:
        cmd1.append("--sources")
    if args.no_gemini:
        cmd1.append("--no-gemini")
    _run(cmd1)
    _check_phase1_outputs()

    # ── Phase 2 ──────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("Phase 2: Neo4j 그래프 적재")
    cmd = [py, "run_phase2.py"]
    if args.reset:
        cmd.append("--reset")
    _run(cmd)
    _check_neo4j_basic()

    # ── Phase 3 ──────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("Phase 3: GDS 알고리즘 (Weighted Degree + Louvain)")
    _run([py, "run_phase3.py"])
    _check_phase3_outputs()

    # ── Phase 2' ─────────────────────────────────────────────────────────
    if not args.no_phase2prime:
        logger.info("=" * 60)
        logger.info("Phase 2': PREREQUISITE + Company cluster_vec")
        _run([py, "run_phase2prime.py"])
        _check_phase2prime_outputs()
    else:
        logger.warning("Phase 2' 생략 — PREREQUISITE 엣지 0, prerequisite conv 미사용")

    # ── Phase 4 ──────────────────────────────────────────────────────────
    if args.skip_phase4:
        logger.info("Phase 4 생략 — API 시작 전 모델 산출물 필요")
        return

    logger.info("=" * 60)
    if args.mock_phase4:
        logger.info("Phase 4 Mock: 학습 없이 랜덤 임베딩")
        _run([py, "run_phase4_mock.py"])
    else:
        logger.info(f"Phase 4 Real 학습: epochs={args.epochs}")
        _run([py, "run_phase4.py", "--epochs", str(args.epochs), *args.phase4_args.split()])

    # ── 최종 검증 ─────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("최종 산출물 검증")
    required = [
        MODELS / "weights.pt",
        MODELS / "embeddings.npy",
        MODELS / "skill_embeddings_trained.npy",
        MODELS / "node_id_map.pkl",
        MODELS / "model_meta.json",
    ]
    missing = [p for p in required if not p.exists()]
    if missing:
        raise RuntimeError(f"Phase 4 산출물 누락: {missing}")
    from src.common.model_meta import ModelMeta
    meta = ModelMeta.load(MODELS / "model_meta.json")
    logger.info(f"✓ ModelMeta: trained={meta.trained}, n_skills={meta.n_skills}, n_jobs={meta.n_jobs}")
    logger.info("=" * 60)
    logger.info("전체 파이프라인 완료")


if __name__ == "__main__":
    main()
