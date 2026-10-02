"""
V1~V4 Ablation 평가 실행 (Neo4j + GNN 산출물 필요).

  python run_eval.py --loo-samples 200
  python run_eval.py --loo-samples 200 --grid          # 보고용 비교표 (기존 방식 vs 개선 방식)
  python run_eval.py --pool-mode legacy --jaccard-threshold 0.3   # 기존(v0.1) 방식 재현
  python run_eval.py --query-scope val                 # 검증 그룹 공고만 질의 (일반화 측정)
  python run_eval.py --skip-testcase -o results/eval.json

v0.2: 평가 프로토콜 옵션 추가. 기본값 = dedup 풀 + Jaccard 0.3 정답 + 전체 질의.
"""

import argparse
import json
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
logger = logging.getLogger("run_eval")


def main():
    parser = argparse.ArgumentParser(description="JobFit V1~V4 ablation 평가")
    parser.add_argument("--loo-samples", type=int, default=200, help="Leave-one-out 샘플 수")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--pool-mode", choices=["dedup", "legacy"], default="dedup")
    parser.add_argument("--jaccard-threshold", type=float, default=0.3,
                        help="LOO 정답 조건의 Jaccard 하한. 0.0 = 같은 카테고리 + 숨긴 스킬 보유만")
    parser.add_argument("--query-scope", choices=["all", "val"], default="all")
    parser.add_argument("--grid", action="store_true",
                        help="legacy/dedup × Jaccard 0.3/0.0 (+ val) 조합을 한 번에 실행")
    parser.add_argument("--skip-loo", action="store_true")
    parser.add_argument("--skip-testcase", action="store_true")
    parser.add_argument("--require-category", action="store_true", help="테스트케이스 정답에 target_category 일치 요구")
    parser.add_argument("-o", "--output", type=str, default=None, help="JSON 결과 저장 경로")
    args = parser.parse_args()

    from src.api.deps import model_store
    from src.eval.evaluator import leave_one_out_eval, testcase_eval
    from src.phase1.skill_normalizer import SkillNormalizer
    from src.common.project_config import get_models_dir

    model_store.load()
    if not model_store.ready:
        raise SystemExit("GNN 모델 로딩 실패 — models/ 산출물 확인. (V4 가 V2 로 조용히 대체되는 것 방지)")
    normalizer = SkillNormalizer.load()

    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    driver = GraphDatabase.driver(uri, auth=(user, password))
    driver.verify_connectivity()

    out: dict = {}
    if not args.skip_loo:
        if args.grid:
            combos = [("legacy", 0.3, "all"), ("dedup", 0.3, "all"), ("dedup", 0.0, "all")]
            si_path = get_models_dir() / "split_info.json"
            if si_path.exists() and json.load(open(si_path, encoding="utf-8")).get("split") == "group":
                combos.append(("dedup", 0.0, "val"))
            out["leave_one_out_grid"] = {}
            for pool_mode, thr, scope in combos:
                key = f"pool={pool_mode}|jac>={thr}|queries={scope}"
                logger.info(f"LOO {key} ...")
                out["leave_one_out_grid"][key] = leave_one_out_eval(
                    driver, model_store, normalizer, n_samples=args.loo_samples, seed=args.seed,
                    pool_mode=pool_mode, jaccard_threshold=thr, query_scope=scope,
                )
        else:
            logger.info("Leave-one-out 평가...")
            out["leave_one_out"] = leave_one_out_eval(
                driver, model_store, normalizer, n_samples=args.loo_samples, seed=args.seed,
                pool_mode=args.pool_mode, jaccard_threshold=args.jaccard_threshold,
                query_scope=args.query_scope,
            )
    if not args.skip_testcase:
        logger.info("테스트케이스 평가...")
        out["testcase"] = testcase_eval(driver, model_store, normalizer,
                                        require_category=args.require_category)

    driver.close()

    text = json.dumps(out, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        out_dir = os.path.dirname(os.path.abspath(args.output))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
        logger.info("저장 완료: %s", args.output)


if __name__ == "__main__":
    main()
