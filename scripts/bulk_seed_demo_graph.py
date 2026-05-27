"""
데모/시각화용 Neo4j 대량 시드 (로컬 부하 완만한 배치)

- 공고(Job) + 회사(Company) + REQUIRES/rev_REQUIRES 약 15,000건 전후
- User 100명: target_category + HAS_SKILL (+ rev_HAS_SKILL)
- 적재 후 category_freq(cf_*) 재계산 + **공고별 REQUIRES로부터 CO_OCCURS 재구성** (Why /explain용)

실행 (프로젝트 루트):
  .venv\\Scripts\\python.exe scripts/bulk_seed_demo_graph.py

환경: .env NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
"""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

CATEGORIES = ["ML/AI", "Backend", "Frontend", "DevOps", "Data", "Mobile", "Security"]

# 카테고리별 스킬 풀 (일부는 여러 직군에 등장)
CAT_SKILLS: dict[str, list[str]] = {
    "ML/AI": [
        "Python", "PyTorch", "TensorFlow", "scikit-learn", "NumPy", "Pandas",
        "Keras", "CUDA", "MLOps", "MLflow", "Experiment Tracking", "Feature Store",
        "Transformer", "NLP", "Computer Vision", "LLM Fine-tuning", "RAG", "Vector DB",
        "Model Serving", "A/B Testing", "Statistics",
    ],
    "Backend": [
        "Python", "Java", "Go", "Kotlin", "Spring Boot", "FastAPI", "Django",
        "Node.js", "PostgreSQL", "MySQL", "Redis", "MongoDB", "Kafka", "gRPC",
        "REST API Design", "Microservices", "Elasticsearch", "Celery", "Docker",
        "JUnit", "Hibernate",
    ],
    "Frontend": [
        "JavaScript", "TypeScript", "React", "Vue", "Angular", "Next.js", "Vite",
        "Webpack", "HTML", "CSS", "Tailwind CSS", "Redux", "React Query", "Jest",
        "Playwright", "Figma Collaboration", "Web Vitals", "SSR", "Storybook",
    ],
    "DevOps": [
        "Linux", "Docker", "Kubernetes", "Helm", "Terraform", "Ansible", "AWS",
        "GCP", "Azure", "CI/CD", "GitHub Actions", "Prometheus", "Grafana",
        "ELK Stack", "Networking Basics", "Git", "Bash", "Argo CD",
    ],
    "Data": [
        "SQL", "PostgreSQL", "BigQuery", "Snowflake", "dbt", "Airflow", "Spark",
        "Python", "Pandas", "Data Modeling", "ETL", "Looker", "Tableau",
        "Data Warehouse", "Streaming Analytics", "Apache Flink", "Kafka",
    ],
    "Mobile": [
        "Swift", "Kotlin", "Jetpack Compose", "SwiftUI", "Flutter", "React Native",
        "iOS", "Android", "REST API Design", "Firebase", "App Store Deployment",
        "Mobile CI", "WebSocket", "Java",
    ],
    "Security": [
        "OWASP", "Penetration Testing", "SIEM", "IAM", "Kubernetes", "Linux",
        "Python", "Threat Modeling", "SOC", "TLS", "Vault", "Zero Trust",
        "Vulnerability Scanning", "Docker",
    ],
}

COMMON = ["Git", "Linux", "REST API Design", "SQL", "Agile", "English Technical Writing"]

NUM_JOBS = 5000
SKILLS_PER_JOB = 3  # 5000 * 3 = 15,000 REQUIRES
NUM_COMPANIES = 300
NUM_USERS = 100
BATCH = 400
RNG_SEED = 42

# 동일 직군 30명 이상이면 competitor가 user_db 모드 — 데모용으로 Backend/Frontend에 비중
USER_CATEGORY_ASSIGNMENT = (
    ["Backend"] * 36
    + ["Frontend"] * 36
    + ["DevOps"] * 10
    + ["ML/AI"] * 10
    + ["Data"] * 4
    + ["Mobile"] * 2
    + ["Security"] * 2
)


def _all_skill_names() -> list[str]:
    s = set()
    for lst in CAT_SKILLS.values():
        s.update(lst)
    s.update(COMMON)
    return sorted(s)


def _chunked(xs: list, n: int):
    for i in range(0, len(xs), n):
        yield xs[i : i + n]


def main() -> int:
    try:
        from neo4j import GraphDatabase
        from src.phase2.graph_loader import compute_category_freq, rebuild_cooccurs_from_requires
    except ImportError as e:
        print(e, file=sys.stderr)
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

    random.seed(RNG_SEED)
    all_skills = _all_skill_names()

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session() as session:
            # 1) Skill 노드 (임베딩 없이 조회용 점수만)
            imp_records = []
            for name in all_skills:
                base = 0.35 + random.random() * 0.55
                mom = random.random() * 0.15
                imp_records.append({
                    "name": name,
                    "importance_score": round(base, 4),
                    "momentum_score": round(mom, 4),
                    "cluster_id": random.randint(0, 24),
                })
            for chunk in _chunked(imp_records, BATCH):
                session.run(
                    """
                    UNWIND $rows AS r
                    MERGE (s:Skill {name: r.name})
                    SET s.importance_score = coalesce(s.importance_score, r.importance_score),
                        s.momentum_score   = coalesce(s.momentum_score, r.momentum_score),
                        s.cluster_id       = coalesce(s.cluster_id, r.cluster_id)
                    """,
                    rows=chunk,
                )
            print(f"[1] Skill MERGE 완료 ({len(imp_records)} 이름)")

            # 2) Company
            comp_rows = [
                {
                    "name": f"SeedDemo Corp {i + 1:03d}",
                    "industry": random.choice(["Technology", "Finance", "Retail", "Other"]),
                    "size_bucket": random.choice(["Startup", "Mid", "Large"]),
                }
                for i in range(NUM_COMPANIES)
            ]
            for chunk in _chunked(comp_rows, BATCH):
                session.run(
                    """
                    UNWIND $rows AS r
                    MERGE (c:Company {name: r.name})
                    SET c.industry = r.industry, c.size_bucket = r.size_bucket
                    """,
                    rows=chunk,
                )
            print(f"[2] Company MERGE 완료 ({len(comp_rows)})")

            # 3) Job + HIRES
            job_rows = []
            for i in range(NUM_JOBS):
                cat = random.choice(CATEGORIES)
                cid = i % NUM_COMPANIES
                company = comp_rows[cid]["name"]
                job_rows.append({
                    "job_id": f"seed_demo_job_{i + 1:06d}",
                    "title": f"{cat} Engineer ({i + 1})",
                    "category": cat,
                    "role": "Engineer",
                    "description": f"Synthetic listing for category {cat}.",
                    "company": company,
                })
            for chunk in _chunked(job_rows, BATCH):
                session.run(
                    """
                    UNWIND $rows AS r
                    MERGE (j:Job {job_id: r.job_id})
                    SET j.title = r.title,
                        j.category = r.category,
                        j.role = r.role,
                        j.description = r.description
                    """,
                    rows=chunk,
                )
            for chunk in _chunked(job_rows, BATCH):
                session.run(
                    """
                    UNWIND $rows AS r
                    MATCH (c:Company {name: r.company})
                    MATCH (j:Job {job_id: r.job_id})
                    MERGE (c)-[:HIRES]->(j)
                    """,
                    rows=chunk,
                )
            print(f"[3] Job + HIRES 완료 ({len(job_rows)})")

            # 4) REQUIRES (+ rev_REQUIRES)
            req_rows = []
            for jr in job_rows:
                cat = jr["category"]
                pool = list(dict.fromkeys(CAT_SKILLS[cat] + COMMON))
                picks = random.sample(pool, k=min(SKILLS_PER_JOB, len(pool)))
                for sk in picks:
                    req_rows.append({"job_id": jr["job_id"], "skill": sk})

            for chunk in _chunked(req_rows, BATCH):
                session.run(
                    """
                    UNWIND $rows AS r
                    MATCH (j:Job {job_id: r.job_id})
                    MATCH (s:Skill {name: r.skill})
                    MERGE (j)-[:REQUIRES {weight: 1.0}]->(s)
                    MERGE (s)-[:rev_REQUIRES]->(j)
                    """,
                    rows=chunk,
                )
            print(f"[4] REQUIRES + rev_REQUIRES 완료 ({len(req_rows)} 관계)")

            # 5) Users + HAS_SKILL
            for i in range(NUM_USERS):
                uid = f"seed_demo_user_{i + 1:03d}"
                cat = USER_CATEGORY_ASSIGNMENT[i]
                pool = list(dict.fromkeys(CAT_SKILLS[cat] + random.sample(COMMON, k=min(3, len(COMMON)))))
                k = min(random.randint(6, 12), len(pool))
                skills = random.sample(pool, k=k)
                session.run(
                    """
                    MERGE (u:User {user_id: $uid})
                    SET u.target_category = $cat,
                        u.name = $name,
                        u.seed_batch = 'bulk_seed_demo_graph'
                    WITH u
                    UNWIND $skills AS sn
                    MATCH (s:Skill {name: sn})
                    MERGE (u)-[:HAS_SKILL]->(s)
                    MERGE (s)-[:rev_HAS_SKILL]->(u)
                    """,
                    uid=uid,
                    cat=cat,
                    name=f"Demo User {i + 1}",
                    skills=skills,
                )
            print(f"[5] User + HAS_SKILL 완료 ({NUM_USERS})")

        print("[6] category_freq(cf_*) 재계산 중… (전체 Skill 속성 초기화 포함)")
        compute_category_freq(driver)

        print("[7] CO_OCCURS 재구성 (공고별 REQUIRES 스킬 쌍)…")
        rebuild_cooccurs_from_requires(driver)

        with driver.session() as session:
            stats = {
                "jobs": session.run("MATCH (j:Job) WHERE j.job_id STARTS WITH 'seed_demo_' RETURN count(j) AS n").single()["n"],
                "req": session.run(
                    "MATCH (j:Job)-[r:REQUIRES]->() WHERE j.job_id STARTS WITH 'seed_demo_' RETURN count(r) AS n"
                ).single()["n"],
                "users": session.run(
                    "MATCH (u:User) WHERE u.user_id STARTS WITH 'seed_demo_user_' RETURN count(u) AS n"
                ).single()["n"],
                "co_occurs": session.run(
                    "MATCH ()-[r:CO_OCCURS]->() RETURN count(r) AS n"
                ).single()["n"],
            }
        print("OK — 요약:", stats)
        print(f"    (이번 실행 기준 신규 공고 id 접두사: seed_demo_job_)")
    except Exception as e:
        print(f"오류: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1
    finally:
        driver.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
