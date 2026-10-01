"""
V1~V4 Ablation 평가 실행 (Neo4j + GNN 산출물 필요).

  python run_eval.py
  python run_eval.py --skip-loo
  python run_eval.py --output results/eval.json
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
    parser.add_argument("--loo-samples", type=int, default=50, help="Leave-one-out 샘플 수")
    parser.add_argument("--skip-loo", action="store_true")
    parser.add_argument("--skip-testcase", action="store_true")
    parser.add_argument("-o", "--output", type=str, default=None, help="JSON 결과 저장 경로")
    args = parser.parse_args()

    from src.api.deps import model_store
    from src.eval.evaluator import leave_one_out_eval, testcase_eval
    from src.phase1.skill_normalizer import SkillNormalizer

    model_store.load()
    normalizer = SkillNormalizer.load()

    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD", "")
    driver = GraphDatabase.driver(uri, auth=(user, password))
    driver.verify_connectivity()

    out: dict = {}
    if not args.skip_loo:
        logger.info("Leave-one-out 평가...")
        out["leave_one_out"] = leave_one_out_eval(
            driver, model_store, normalizer, n_samples=args.loo_samples
        )
    if not args.skip_testcase:
        logger.info("테스트케이스 평가...")
        out["testcase"] = testcase_eval(driver, model_store, normalizer)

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
