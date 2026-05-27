"""
Phase 2 - Step 0: Neo4j 스키마 및 인덱스 초기화
노드 유니크 제약조건 + 검색용 인덱스 생성
"""

import logging
from neo4j import Driver

logger = logging.getLogger(__name__)

CONSTRAINTS = [
    "CREATE CONSTRAINT company_name IF NOT EXISTS FOR (c:Company) REQUIRE c.name IS UNIQUE",
    "CREATE CONSTRAINT job_id IF NOT EXISTS FOR (j:Job) REQUIRE j.job_id IS UNIQUE",
    "CREATE CONSTRAINT skill_name IF NOT EXISTS FOR (s:Skill) REQUIRE s.name IS UNIQUE",
    "CREATE CONSTRAINT user_id IF NOT EXISTS FOR (u:User) REQUIRE u.user_id IS UNIQUE",
]

INDEXES = [
    "CREATE INDEX job_category IF NOT EXISTS FOR (j:Job) ON (j.category)",
    "CREATE INDEX skill_cluster IF NOT EXISTS FOR (s:Skill) ON (s.cluster_id)",
    "CREATE INDEX skill_importance IF NOT EXISTS FOR (s:Skill) ON (s.importance_score)",
]


def init_schema(driver: Driver) -> None:
    with driver.session() as session:
        for stmt in CONSTRAINTS:
            session.run(stmt)
            logger.debug(f"제약조건: {stmt[:60]}...")
        for stmt in INDEXES:
            session.run(stmt)
            logger.debug(f"인덱스: {stmt[:60]}...")
    logger.info("스키마/인덱스 초기화 완료")
