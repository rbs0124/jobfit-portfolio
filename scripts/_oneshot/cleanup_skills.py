"""
스킬 중복/카테고리 중복 정리
- 카테고리명과 동일한 스킬 삭제
- 소문자 중복 스킬을 정규 버전으로 머지
"""

import json
import logging
import os
import pickle
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
logger = logging.getLogger("cleanup")

PROCESSED = Path("data/processed")

# 머지 맵: {제거할 스킬 → 대체할 정규 스킬}  (None이면 그냥 삭제)
MERGE_MAP = {
    # 카테고리명과 동일 → 삭제
    "devops":                   None,
    # 소문자 중복 → 정규 버전으로 머지
    "ui":                       "UI Design",
    "ux":                       "UX Design",
    "user experience":          "UX Design",
    "user experience (ux)":     "UX Design",
    "user interface":           "UI Design",
    "big data technologies":    "Big Data",
    "continuous deployment":    "CI/CD",
    "continuous integration":   "CI/CD",
    "cross-platform development": None,   # 대체 없음, 삭제
}


def get_driver():
    return GraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://127.0.0.1:7687"),
        auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "")),
    )


def cleanup_neo4j(driver):
    with driver.session() as session:
        for bad, canonical in MERGE_MAP.items():
            if canonical:
                # REQUIRES 엣지를 정규 스킬로 이전 후 구 노드 삭제
                result = session.run("""
                    MATCH (j:Job)-[r:REQUIRES]->(bad:Skill {name: $bad})
                    MATCH (good:Skill {name: $good})
                    MERGE (j)-[:REQUIRES {weight: 1.0}]->(good)
                    MERGE (good)-[:rev_REQUIRES]->(j)
                    DELETE r
                    RETURN count(j) AS moved
                """, bad=bad, good=canonical)
                moved = result.single()["moved"]
                logger.info(f"  '{bad}' → '{canonical}': {moved}개 REQUIRES 이전")

                # rev_REQUIRES도 정리 후 노드 삭제
                session.run("""
                    MATCH (bad:Skill {name: $bad})
                    DETACH DELETE bad
                """, bad=bad)
            else:
                # 그냥 삭제
                result = session.run("""
                    MATCH (bad:Skill {name: $bad})
                    DETACH DELETE bad
                    RETURN count(bad) AS deleted
                """, bad=bad)
                logger.info(f"  '{bad}' 삭제 (REQUIRES 엣지 포함)")


def cleanup_canonical_json():
    with open(PROCESSED / "canonical_skills.json", encoding="utf-8") as f:
        skills = json.load(f)

    remove_set = set(MERGE_MAP.keys())
    cleaned = [s for s in skills if s not in remove_set]
    removed = len(skills) - len(cleaned)

    with open(PROCESSED / "canonical_skills.json", "w", encoding="utf-8") as f:
        json.dump(cleaned, f, ensure_ascii=False, indent=2)

    logger.info(f"canonical_skills.json: {len(skills)} → {len(cleaned)}개 ({removed}개 제거)")
    return cleaned


if __name__ == "__main__":
    logger.info("=== 스킬 정리 시작 ===")

    logger.info("1) canonical_skills.json 정리")
    cleanup_canonical_json()

    logger.info("2) Neo4j 스킬 노드 정리")
    driver = get_driver()
    driver.verify_connectivity()
    cleanup_neo4j(driver)
    driver.close()

    # 검증
    driver = get_driver()
    with driver.session() as session:
        n = session.run("MATCH (s:Skill) RETURN count(s) AS n").single()["n"]
        r = session.run("MATCH ()-[r:REQUIRES]->() RETURN count(r) AS n").single()["n"]
        logger.info(f"정리 후: Skill={n}개, REQUIRES={r}개")
    driver.close()

    logger.info("=== 완료 ===")
