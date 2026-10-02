"""
전체 시스템 헬스체크
- API 엔드포인트 순차 테스트
- Neo4j / PostgreSQL 연결
- 모델 파일 존재 여부
- 설정 일관성
"""
import os, json, sys, time
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
ROOT = Path(__file__).parent.parent

PASS = "✅"
FAIL = "❌"
WARN = "⚠ "

results = []

def check(label, ok, detail=""):
    icon = PASS if ok else FAIL
    results.append((icon, label, detail))
    print(f"  {icon}  {label}" + (f"  →  {detail}" if detail else ""))

def section(title):
    print(f"\n{'='*55}")
    print(f"  {title}")
    print(f"{'='*55}")

# ── 1. 파일 존재 여부 ─────────────────────────────────────────────────────────
section("1. 필수 파일 / 모델")

files = {
    "models/weights.pt":                    "GNN 가중치",
    "models/embeddings.npy":                "Job 임베딩",
    "models/node_id_map.pkl":               "노드 ID 맵",
    "data/processed/canonical_skills.json": "Canonical 스킬 목록",
    "data/processed/canonical_skill_map.pkl": "스킬 정규화 맵",
    "data/processed/skill_embeddings.npy":  "스킬 임베딩",
    "config/paths.json":                    "경로 설정",
    "config/skill_aliases.json":            "스킬 alias 사전",
    ".env":                                 "환경변수",
}
for path, label in files.items():
    fp = ROOT / path
    check(label, fp.exists(), str(fp.stat().st_size) + " bytes" if fp.exists() else "파일 없음")

# ── 2. 환경변수 ───────────────────────────────────────────────────────────────
section("2. 환경변수")
env_checks = {
    "NEO4J_URI": os.getenv("NEO4J_URI"),
    "NEO4J_USER": os.getenv("NEO4J_USER"),
    "NEO4J_PASSWORD": os.getenv("NEO4J_PASSWORD"),
    "POSTGRES_URL": os.getenv("POSTGRES_URL"),
    "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY"),
    "SECRET_KEY": os.getenv("SECRET_KEY"),
}
for k, v in env_checks.items():
    ok = bool(v and v != "change_this_to_a_long_random_string")
    warn = " (기본값 — 변경 권장)" if v == "change_this_to_a_long_random_string" else ""
    secret = k in ("NEO4J_PASSWORD", "POSTGRES_URL", "GEMINI_API_KEY", "SECRET_KEY")
    shown = ("설정됨(" + str(len(v)) + "자, 값 숨김)" if secret else (v[:20] + "..." if len(v) > 20 else v)) if v else "없음"
    check(k, ok, shown + warn)  # v0.2: 비밀값 앞 20자 출력 금지

# ── 3. Neo4j 연결 + 데이터 ────────────────────────────────────────────────────
section("3. Neo4j")
try:
    from neo4j import GraphDatabase
    driver = GraphDatabase.driver(
        os.getenv("NEO4J_URI"),
        auth=(os.getenv("NEO4J_USER"), os.getenv("NEO4J_PASSWORD"))
    )
    with driver.session() as s:
        check("연결", True)
        n_jobs    = s.run("MATCH (j:Job) RETURN count(*) AS n").single()["n"]
        n_skills  = s.run("MATCH (s:Skill) RETURN count(*) AS n").single()["n"]
        n_company = s.run("MATCH (c:Company) RETURN count(*) AS n").single()["n"]
        n_users   = s.run("MATCH (u:User) RETURN count(*) AS n").single()["n"]
        n_req     = s.run("MATCH ()-[r:REQUIRES]->() RETURN count(*) AS n").single()["n"]
        n_co      = s.run("MATCH ()-[r:CO_OCCURS]->() RETURN count(*) AS n").single()["n"]
        n_prereq  = s.run("MATCH ()-[r:PREREQUISITE]->() RETURN count(*) AS n").single()["n"]
        n_rev_req = s.run("MATCH ()-[r:rev_REQUIRES]->() RETURN count(*) AS n").single()["n"]

        check("Job 노드",    n_jobs > 0,    f"{n_jobs}개")
        check("Skill 노드",  n_skills > 0,  f"{n_skills}개")
        check("Company 노드",n_company > 0, f"{n_company}개")
        check("User 노드",   True,          f"{n_users}개")
        check("REQUIRES 엣지",  n_req > 0,  f"{n_req}개")
        check("CO_OCCURS 엣지", n_co > 0,   f"{n_co}개")
        check("PREREQUISITE 엣지", n_prereq >= 0, f"{n_prereq}개")
        check("rev_REQUIRES 엣지", n_rev_req > 0, f"{n_rev_req}개")

        # importance_score / cluster_id 갱신 여부
        n_imp = s.run("MATCH (s:Skill) WHERE s.importance_score IS NOT NULL RETURN count(*) AS n").single()["n"]
        n_cl  = s.run("MATCH (s:Skill) WHERE s.cluster_id IS NOT NULL RETURN count(*) AS n").single()["n"]
        check("importance_score 갱신", n_imp == n_skills, f"{n_imp}/{n_skills}")
        check("cluster_id 갱신",       n_cl == n_skills,  f"{n_cl}/{n_skills}")

    driver.close()
except Exception as e:
    check("연결", False, str(e))

# ── 4. PostgreSQL 연결 ────────────────────────────────────────────────────────
section("4. PostgreSQL")
try:
    from sqlalchemy import create_engine, text
    engine = create_engine(os.getenv("POSTGRES_URL"))
    with engine.connect() as conn:
        check("연결", True)
        n_users_pg = conn.execute(text("SELECT COUNT(*) FROM users")).scalar()
        check("users 테이블", True, f"{n_users_pg}명 등록")
except Exception as e:
    check("연결", False, str(e))

# ── 5. GNN 모델 로드 ──────────────────────────────────────────────────────────
section("5. GNN 모델")
try:
    import numpy as np, pickle, torch
    emb = np.load(ROOT / "models/embeddings.npy")
    check("job embeddings shape", emb.ndim == 2, f"{emb.shape}")
    check("embedding dim", emb.shape[1] == 128, f"dim={emb.shape[1]}")

    with open(ROOT / "models/node_id_map.pkl", "rb") as f:
        nmap = pickle.load(f)
    check("node_id_map keys", set(nmap.keys()) >= {"job"}, str(set(nmap.keys())))
    check("job count 일치", len(nmap.get("job", {})) == emb.shape[0],
          f"map={len(nmap.get('job', {}))} emb={emb.shape[0]}")
except Exception as e:
    check("로드", False, str(e))

# ── 6. SkillNormalizer ────────────────────────────────────────────────────────
section("6. SkillNormalizer")
try:
    sys.path.insert(0, str(ROOT))
    from src.phase1.skill_normalizer import SkillNormalizer
    n = SkillNormalizer.load()
    check("로드", True, f"canonical {len(n.canonical_skills)}개")
    tests = [
        ("자바", "Java"), ("파이썬", "Python"), ("k8s", "Kubernetes"),
        ("tensorflow", "TensorFlow"), ("React", "React"),
    ]
    for raw, expected in tests:
        result = n.normalize_skill_list([raw])
        ok = expected in result
        check(f"normalize('{raw}')", ok, f"→ {result}")
    suggest = n.suggest_skills("Py", 3)
    check("suggest('Py')", len(suggest) > 0, str(suggest))
except Exception as e:
    check("로드", False, str(e))

# ── 7. API 엔드포인트 ─────────────────────────────────────────────────────────
section("7. API 엔드포인트 (localhost:8001)")
try:
    import requests
    BASE = "http://localhost:8001"

    # health
    r = requests.get(f"{BASE}/health", timeout=5)
    check("/health", r.status_code == 200, r.json().get("status"))

    # 로그인 (선택: .env 에 JOBFIT_TEST_EMAIL / JOBFIT_TEST_PASSWORD 설정)
    token = None
    test_email = os.getenv("JOBFIT_TEST_EMAIL")
    test_pw = os.getenv("JOBFIT_TEST_PASSWORD")
    if test_email and test_pw:
        r = requests.post(f"{BASE}/auth/login",
            json={"email": test_email, "password": test_pw}, timeout=10)
        if r.status_code == 200:
            token = r.json().get("access_token")
            check("/auth/login", True, "token OK")
        else:
            check("/auth/login", False, f"{r.status_code} {r.text[:80]}")
    else:
        check("/auth/login", True, "skipped — set JOBFIT_TEST_EMAIL & JOBFIT_TEST_PASSWORD for login test")

    headers = {"Authorization": f"Bearer {token}"} if token else {}

    # skills/normalize
    r = requests.post(f"{BASE}/skills/normalize",
        json={"skills": ["Python", "자바", "도커"]}, timeout=10)
    check("/skills/normalize", r.status_code == 200, str(r.json().get("results", [])[:2]))

    # skills/suggest
    r = requests.get(f"{BASE}/skills/suggest", params={"q": "py"}, timeout=10)
    check("/skills/suggest", r.status_code == 200, str(r.json().get("suggestions", [])))

    # jobs/match
    r = requests.post(f"{BASE}/jobs/match",
        json={"skills": ["Python", "SQL", "Machine Learning", "TensorFlow", "Docker"]},
        timeout=15)
    check("/jobs/match", r.status_code == 200,
          f"mode={r.json().get('mode')} jobs={len(r.json().get('jobs',[]))}")

    # jobs/gap
    job_id = None
    if r.status_code == 200 and r.json().get("jobs"):
        job_id = r.json()["jobs"][0].get("job_id")
    if job_id:
        r2 = requests.post(f"{BASE}/jobs/gap",
            json={"skills": ["Python"], "job_id": job_id}, timeout=10)
        check("/jobs/gap", r2.status_code == 200,
              f"missing={len(r2.json().get('missing_skills',[]))}")
    else:
        check("/jobs/gap", False, "job_id 없음")

    # trends
    r = requests.get(f"{BASE}/trends/skills", params={"top_n": 5}, timeout=10)
    check("/trends/skills", r.status_code == 200,
          f"skills={len(r.json().get('skills', []))}")

    r = requests.get(f"{BASE}/trends/rising", timeout=10)
    check("/trends/rising", r.status_code == 200,
          f"skills={len(r.json().get('skills', []))}")

    r = requests.get(f"{BASE}/trends/clusters", timeout=10)
    check("/trends/clusters", r.status_code == 200,
          f"clusters={r.json().get('total_clusters')}")

    # company
    r = requests.get(f"{BASE}/company/list", timeout=10)
    check("/company/list", r.status_code == 200,
          f"companies={len(r.json().get('companies', []))}")

    # competitor
    r = requests.post(f"{BASE}/competitor/compare",
        json={"skills": ["Python", "SQL"], "category": "Data"}, timeout=10)
    check("/competitor/compare", r.status_code == 200,
          f"coverage={r.json().get('coverage_pct')}%")

    # roadmap
    r = requests.post(f"{BASE}/roadmap/start",
        json={"skills": ["Python", "SQL"]}, timeout=10)
    check("/roadmap/start", r.status_code == 200,
          f"task_id={'있음' if r.json().get('task_id') else '없음'}")

    if r.status_code == 200:
        tid = r.json()["task_id"]
        time.sleep(3)
        r2 = requests.get(f"{BASE}/roadmap/status/{tid}", timeout=5)
        check("/roadmap/status", r2.status_code == 200,
              f"status={r2.json().get('status')}")

    # explain
    if job_id:
        r = requests.post(f"{BASE}/explain/job",
            json={"job_id": job_id, "skills": ["Python", "SQL"]}, timeout=10)
        check("/explain/job", r.status_code == 200,
              f"nodes={len(r.json().get('graph',{}).get('nodes',[]))}")

except Exception as e:
    check("API 연결", False, str(e))

# ── 결과 요약 ─────────────────────────────────────────────────────────────────
section("요약")
total = len(results)
passed = sum(1 for r in results if r[0] == PASS)
failed = sum(1 for r in results if r[0] == FAIL)
print(f"  통과: {passed}/{total}   실패: {failed}/{total}")
if failed:
    print("\n  실패 항목:")
    for icon, label, detail in results:
        if icon == FAIL:
            print(f"    {icon} {label}: {detail}")
