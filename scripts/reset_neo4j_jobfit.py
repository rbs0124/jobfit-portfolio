"""
Neo4j를 비우고 JobFit 데모 그래프를 다시 적재합니다.

1) MATCH (n) DETACH DELETE n
2) 제약/인덱스 (init_schema)
3) bulk_seed_demo_graph.py — Job, Company, Skill, REQUIRES, CO_OCCURS, cf_*, 데모 User
4) seed_roadmap_sample_graph.py — PREREQUISITE

Neo4j의 (:User) 포함 전부 삭제됩니다.

실행 (프로젝트 루트):
  .venv\\Scripts\\python.exe scripts/reset_neo4j_jobfit.py

인증: .env 의 NEO4J_* (비번 없으면 docker-compose 기본 jobfit_password 시도)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _neo4j_auth() -> tuple[str, str, str]:
    load_dotenv(ROOT / ".env")
    uri = (os.getenv("NEO4J_URI") or "bolt://localhost:7687").strip()
    user = (os.getenv("NEO4J_USER") or "neo4j").strip()
    password = (os.getenv("NEO4J_PASSWORD") or "").strip()
    if not password:
        password = "jobfit_password"
        print(
            "NEO4J_PASSWORD 없음 — docker-compose 기본값 jobfit_password 사용 "
            "(다르면 .env에 설정)",
            file=sys.stderr,
        )
    return uri, user, password


def main() -> int:
    try:
        from neo4j import GraphDatabase
    except ImportError:
        print("neo4j 드라이버가 없습니다.", file=sys.stderr)
        return 1

    sys.path.insert(0, str(ROOT))
    uri, user, password = _neo4j_auth()

    from src.phase2.schema import init_schema

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        driver.verify_connectivity()
        print("[0] Neo4j 전체 삭제 …")
        with driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
        print("    완료")
        print("[0b] 스키마/인덱스 …")
        init_schema(driver)
        print("    완료")
    except Exception as e:
        print(f"Neo4j 오류: {e}", file=sys.stderr)
        return 1
    finally:
        driver.close()

    env = os.environ.copy()
    env["NEO4J_URI"] = uri
    env["NEO4J_USER"] = user
    env["NEO4J_PASSWORD"] = password

    exe = sys.executable
    for script in ("bulk_seed_demo_graph.py", "seed_roadmap_sample_graph.py"):
        path = ROOT / "scripts" / script
        print(f"실행: {path.name}")
        r = subprocess.run([exe, str(path)], cwd=str(ROOT), env=env)
        if r.returncode != 0:
            print(f"실패: {script} (exit {r.returncode})", file=sys.stderr)
            return r.returncode

    print("OK — Neo4j를 JobFit 시드로 초기화했습니다. (CO_OCCURS·PREREQUISITE 포함)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
