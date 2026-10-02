"""
Phase 7: 평가 실행
- Ablation V1~V4 (테스트케이스 + Leave-one-out)
- 결과를 data/processed/eval_results.json 에 저장

C7/C15 수정: default 가 smart_relevant=True (category + Jaccard ≥ 0.3 필터).
  python run_phase7.py                  # 정직한 baseline (default)
  python run_phase7.py --legacy-eval    # 이전 inflated relevant (비교용)
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("phase7")

# ── 경로 설정 ─────────────────────────────────────────────────────────────────
ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "data" / "processed"
OUT_DIR.mkdir(parents=True, exist_ok=True)
RESULT_PATH = OUT_DIR / "eval_results.json"


def main():
    parser = argparse.ArgumentParser(description="JobFit Phase 7 평가")
    parser.add_argument(
        "--legacy-eval", action="store_true",
        help="이전 inflated relevant 정의 사용 (held-out 보유 모든 공고 relevant). "
             "C7 차단 전 baseline 비교용",
    )
    parser.add_argument("--n-samples", type=int, default=50, help="LOO 샘플 수")
    args = parser.parse_args()
    smart_relevant = not args.legacy_eval

    logger.info("=== Phase 7: 평가 시작 ===")
    logger.info(
        f"  Evaluation mode: {'smart_relevant (정직)' if smart_relevant else 'legacy inflated'}"
    )

    # Neo4j 연결
    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    driver = GraphDatabase.driver(uri, auth=(user, password))

    # GNN ModelStore 로드
    from src.api.deps import ModelStore
    store = ModelStore()
    store.load()
    logger.info(f"GNN ready: {store.ready}")

    # SkillNormalizer 로드
    from src.phase1.skill_normalizer import SkillNormalizer
    normalizer = SkillNormalizer.load()
    logger.info("SkillNormalizer 로드 완료")

    from src.eval.evaluator import testcase_eval, leave_one_out_eval

    # 1. 테스트케이스 평가
    logger.info("--- 테스트케이스 평가 (30개) ---")
    tc_results = testcase_eval(driver, store, normalizer)
    logger.info(f"평가된 케이스: {tc_results['evaluated']} / {tc_results['n_cases']}")
    logger.info("평균 점수:")
    for model, scores in tc_results["averages"].items():
        logger.info(f"  {model}: {scores}")

    # 2. Leave-one-out 평가
    logger.info(f"--- Leave-one-out 평가 (n={args.n_samples}, smart_relevant={smart_relevant}) ---")
    loo_results = leave_one_out_eval(
        driver, store, normalizer,
        n_samples=args.n_samples,
        smart_relevant=smart_relevant,        # C7: default True
        jaccard_threshold=0.3,
    )
    loo_results["eval_mode"] = "smart_relevant" if smart_relevant else "legacy_inflated"
    logger.info(f"샘플 수: {loo_results.get('n_samples', 0)}")
    for model in ["V1_keyword", "V2_jaccard", "V3_weighted_jaccard", "V4_graphsage", "V4_pure"]:
        scores = loo_results.get(model, {})
        logger.info(f"  {model}: {scores}")

    # 3. 결과 저장
    output = {
        "generated_at": datetime.now().isoformat(),
        "testcase_eval": tc_results,
        "leave_one_out_eval": loo_results,
    }
    with open(RESULT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    logger.info(f"결과 저장: {RESULT_PATH}")

    # 4. 요약 출력
    _print_summary(tc_results, loo_results)

    driver.close()
    logger.info("=== Phase 7 완료 ===")


def _print_summary(tc: dict, loo: dict):
    print("\n" + "=" * 60)
    print("📊 Ablation Study 결과 요약")
    print("=" * 60)

    models = ["V1_keyword", "V2_jaccard", "V3_weighted_jaccard", "V4_graphsage", "V4_pure"]
    labels = ["V1 키워드", "V2 Jaccard", "V3 가중치Jaccard", "V4 GraphSAGE", "V4 GNN만(재정렬X)"]

    print("\n[테스트케이스 기반]")
    print(f"{'모델':<20} {'P@5':>8} {'P@10':>8} {'NDCG@10':>10}")
    print("-" * 50)
    for m, label in zip(models, labels):
        s = tc["averages"].get(m, {})
        print(f"{label:<20} {s.get('P@5', 0):>8.4f} {s.get('P@10', 0):>8.4f} {s.get('NDCG@10', 0):>10.4f}")

    print("\n[Leave-one-out]")
    print(f"{'모델':<20} {'P@5':>8} {'P@10':>8} {'NDCG@10':>10}")
    print("-" * 50)
    for m, label in zip(models, labels):
        s = loo.get(m, {})
        print(f"{label:<20} {s.get('P@5', 0):>8.4f} {s.get('P@10', 0):>8.4f} {s.get('NDCG@10', 0):>10.4f}")
    print("=" * 60)


if __name__ == "__main__":
    main()
