"""
로컬 개발용: Skill 노드 + PREREQUISITE(선행) 엣지 샘플 적재.
로드맵 API가 갭 subgraph에서 관계를 읽어 올 때 그래프가 비지 않도록 합니다.

실행 (프로젝트 루트):
  .venv\\Scripts\\python.exe scripts/seed_roadmap_sample_graph.py

환경: .env 의 NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# (선행 src —> 후행 dst) · 글로벌 DAG, 갭 집합 안에서만 엣지를 쿼리함
EDGES: list[tuple[str, str, float]] = [
    ("HTTP", "REST API Design", 0.72),
    ("Linux", "Docker", 0.88),
    ("Networking Basics", "Docker", 0.76),
    ("Docker", "Kubernetes", 0.90),
    ("Linux", "Kubernetes", 0.70),
    ("Kubernetes", "Helm", 0.78),
    ("Python", "FastAPI", 0.86),
    ("Python", "Django", 0.84),
    ("SQL", "PostgreSQL", 0.80),
    ("JavaScript", "TypeScript", 0.82),
    ("TypeScript", "React", 0.88),
    ("Git", "GitHub Actions", 0.74),
    ("Docker", "Docker Compose", 0.79),
]

# 모든 스킬에 importance (갭 조회 ORDER BY importance DESC 용, 0~1 권장)
IMPORTANCE: dict[str, float] = {}
for src, dst, conf in EDGES:
    IMPORTANCE.setdefault(src, 0.55 + conf * 0.2)
    IMPORTANCE.setdefault(dst, 0.50 + conf * 0.25)


def main() -> int:
    try:
        from neo4j import GraphDatabase
    except ImportError:
        print("neo4j 드라이버가 없습니다. pip install neo4j", file=sys.stderr)
        return 1

    uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    user = os.getenv("NEO4J_USER", "neo4j")
    password = (os.getenv("NEO4J_PASSWORD") or "").strip()
    if not password:
        password = "jobfit_password"
        print(
            "NEO4J_PASSWORD 미설정 — docker-compose 기본값(jobfit_password) 사용",
            file=sys.stderr,
        )

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session() as session:
            for name, imp in IMPORTANCE.items():
                session.run(
                    """
                    MERGE (s:Skill {name: $name})
                    ON CREATE SET s.importance_score = $imp
                    ON MATCH SET s.importance_score = coalesce(s.importance_score, $imp)
                    """,
                    name=name,
                    imp=float(imp),
                )

            n_edge = 0
            for src, dst, conf in EDGES:
                session.run(
                    """
                    MERGE (a:Skill {name: $src})
                    MERGE (b:Skill {name: $dst})
                    MERGE (a)-[r:PREREQUISITE]->(b)
                    ON CREATE SET
                      r.parallel = false,
                      r.source = 'sample_seed',
                      r.confidence = $conf
                    """,
                    src=src,
                    dst=dst,
                    conf=float(conf),
                )
                n_edge += 1

            n_skills = session.run("MATCH (s:Skill) RETURN count(*) AS n").single()["n"]
            n_pr = session.run("MATCH ()-[r:PREREQUISITE]->() RETURN count(*) AS n").single()["n"]

        print(f"OK — Skill 노드(전체): {n_skills}, PREREQUISITE(전체): {n_pr}")
        print(f"     이번 시드 엣지: {n_edge} (MERGE 로 중복 실행 안전)")
    except Exception as e:
        print(f"Neo4j 오류: {e}", file=sys.stderr)
        return 1
    finally:
        driver.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
