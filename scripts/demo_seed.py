"""
시연 준비: 시연 계정과 직군별 예시 지원자를 자동으로 넣는다 (2026-11-20).

  demo_setup.bat                         # = python scripts/demo_seed.py
  python scripts/demo_seed.py --reset    # 이 스크립트가 넣은 계정만 모두 지움

준비: Docker(Neo4j·PostgreSQL)와 백엔드(8001)가 켜져 있어야 한다. 회원가입·프로필·프리셋은 실제 API 로 넣는다.

넣는 것
- 시연 계정 1개: jobfit.demo@example.com / JobfitDemo2026! (Backend, 스킬 5개, 스킬 프리셋 3개)
- 예시 지원자: 7개 직군 × 6명. 커리어 멘토의 '동료 비교'는 같은 직군 5명 이상부터 나오므로 6명.
  스킬은 그 직군 국내 공고 하나의 필수 스킬(4~12개 공고에서 최대 8개)을 그대로 쓴다 (seed 고정, 매번 같음).
  Neo4j User.sample = true 로 표시하고, 화면은 "시연용 예시 지원자 N명 포함"이라고 알린다 (competitor.py).
여러 번 실행해도 된다 (이미 있는 계정은 건너뛰고 표시만 맞춤).
"""
from __future__ import annotations

import json
import os
import random
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = os.getenv("JOBFIT_API", "http://127.0.0.1:8001")
CATS = ["Backend", "Frontend", "ML/AI", "Data", "DevOps", "Mobile", "Security"]
PER_CAT, SEED = 6, 20261120
DEMO = {"email": "jobfit.demo@example.com", "password": "JobfitDemo2026!", "name": "시연 계정",
        "target_category": "Backend", "skills": ["Java", "Spring Boot", "MySQL", "Docker", "Git"]}
PRESETS = {"백엔드 기본": ["Java", "Spring Boot", "MySQL", "Redis", "Docker"],
           "데이터 엔지니어 전환": ["Python", "SQL", "Apache Spark", "Apache Airflow", "Kafka"],
           "프론트엔드": ["JavaScript", "TypeScript", "React", "Next.js", "CSS"]}


def sample_email(cat: str, i: int) -> str:
    return f"sample_{cat.lower().replace('/', '')}_{i}@example.com"


def call(method: str, path: str, body=None, token: str | None = None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def env():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")


def neo4j_driver():
    from neo4j import GraphDatabase
    return GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"),
                                auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "")))


def peer_skills(neo) -> dict[str, list[list[str]]]:
    """직군마다 국내 공고 6개를 골라 그 공고의 필수 스킬을 예시 지원자 스킬로."""
    rng = random.Random(SEED)
    out = {}
    with neo.session() as s:
        for cat in CATS:
            rows = s.run("""MATCH (j:Job {source: 'wanted', category: $cat})-[:REQUIRES]->(k:Skill)
                            WITH j, collect(k.name) AS sk WHERE size(sk) >= 4 AND size(sk) <= 12
                            RETURN j.job_id AS id, sk ORDER BY id""", cat=cat).data()
            picks = rng.sample(rows, min(PER_CAT, len(rows)))
            out[cat] = [sorted(r["sk"])[:8] for r in picks]
    return out


def ensure_user(email, password, name, cat, skills) -> str | None:
    code, r = call("POST", "/auth/register", {"email": email, "password": password, "name": name,
                                               "skills": skills, "target_category": cat})
    if code == 201:
        return "new"
    if code == 409:
        return "exists"
    print(f"  ! {email} 가입 실패 ({code}): {r}")
    return None


def setup() -> None:
    code, _ = call("GET", "/health")
    if code != 200:
        sys.exit(f"백엔드({API})가 응답하지 않습니다. start.bat 또는 python run_server.py 로 먼저 켜세요.")
    neo = neo4j_driver()
    made = {"new": 0, "exists": 0}

    print("1/3 예시 지원자 (직군 7개 × 6명)")
    for cat, sets in peer_skills(neo).items():
        for i, sk in enumerate(sets, 1):
            st = ensure_user(sample_email(cat, i), secrets.token_urlsafe(12), f"예시 지원자 {cat} {i}", cat, sk)
            if st:
                made[st] += 1
    print(f"  새로 {made['new']}명, 이미 있음 {made['exists']}명")

    print("2/3 시연 계정")
    st = ensure_user(DEMO["email"], DEMO["password"], DEMO["name"], DEMO["target_category"], DEMO["skills"])
    code, tok = call("POST", "/auth/login", {"email": DEMO["email"], "password": DEMO["password"]})
    if code != 200:
        sys.exit(f"시연 계정 로그인 실패 ({code}): {tok} — 다른 비밀번호로 이미 만들어졌다면 --reset 후 다시 실행하세요.")
    token = tok["access_token"]
    call("PATCH", "/auth/me", {"target_category": DEMO["target_category"], "skills": DEMO["skills"]}, token)
    _, have = call("GET", "/skills/presets", token=token)
    have_names = {p["name"] for p in (have or {}).get("presets", [])}
    for name, sk in PRESETS.items():
        if name not in have_names:
            call("POST", "/skills/presets", {"name": name, "skills": sk}, token)
    print(f"  {'만듦' if st == 'new' else '이미 있음 (프로필·프리셋 맞춤)'}")

    print("3/3 예시 표시 (Neo4j User.sample = true)")
    emails = [sample_email(c, i) for c in CATS for i in range(1, PER_CAT + 1)] + [DEMO["email"]]
    with neo.session() as s:
        n = s.run("MATCH (u:User) WHERE u.email IN $e SET u.sample = true RETURN count(u) AS n", e=emails).single()["n"]
    neo.close()
    print(f"  {n}개 계정 표시\n\n완료. 화면 http://localhost:5173 에서 로그인:\n  이메일 {DEMO['email']}\n  비밀번호 {DEMO['password']}")


def reset() -> None:
    from sqlalchemy import create_engine, text
    emails = [sample_email(c, i) for c in CATS for i in range(1, PER_CAT + 1)] + [DEMO["email"]]
    neo = neo4j_driver()
    with neo.session() as s:
        n = s.run("MATCH (u:User) WHERE u.email IN $e DETACH DELETE u RETURN count(*) AS n", e=emails).single()["n"]
    neo.close()
    eng = create_engine(os.getenv("POSTGRES_URL", "postgresql://jobfit:jobfit_password@localhost:5432/jobfit"))
    with eng.begin() as c:
        ids = [r[0] for r in c.execute(text("SELECT user_id FROM users WHERE email = ANY(:e)"), {"e": emails})]
        if ids:
            c.execute(text("DELETE FROM user_skill_presets WHERE user_id = ANY(:i)"), {"i": ids})
            c.execute(text("DELETE FROM users WHERE user_id = ANY(:i)"), {"i": ids})
    print(f"지움: Neo4j {n}개, PostgreSQL {len(ids)}개")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    env()
    reset() if "--reset" in sys.argv else setup()
