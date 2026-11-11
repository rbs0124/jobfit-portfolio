"""2026-11-12 서비스 수정 확인: 추천 점수 필드·직군 필터 안내, 기업 목록 제외, explain 의 gnn_score 제거, 트렌드 배치."""

from types import SimpleNamespace

from src.api.routers import company, explain, jobs
from src.scheduler import trends


class Norm:
    def normalize_skill_list(self, skills):
        return skills


class FakeNeo4j:
    """쿼리 문자열에 들어 있는 키워드로 돌려줄 행을 고른다."""

    def __init__(self, by_keyword):
        self.by_keyword, self.calls = by_keyword, []

    def run(self, query, **params):
        self.calls.append((query, params))
        for kw, rows in self.by_keyword.items():
            if kw in query:
                return [dict(r) for r in rows]
        return []


def _match(monkeypatch, job_skills, category):
    """match_jobs 를 가짜 후보·재정렬로 실행 (모델·Neo4j 없이)."""
    ids = [f"wanted:{i}" for i in range(len(job_skills))]
    monkeypatch.setattr(jobs, "get_normalizer", lambda: Norm())
    monkeypatch.setattr(jobs, "get_cold_start_min_skills", lambda: 2)
    monkeypatch.setattr(jobs, "_skillmean_candidates", lambda *a, **k: [(j, 0.9 - 0.1 * n) for n, j in enumerate(ids)])
    monkeypatch.setattr(jobs, "_role_direction_rerank", lambda s, cands, neo: {j: (1.0 - 0.1 * n, 0.3) for n, (j, _) in enumerate(cands)})
    rows = [{"job_id": j, "title": "t", "category": category or "Backend", "company": "c", "salary_range": None, "job_skills": sk}
            for j, sk in zip(ids, job_skills)]
    store = SimpleNamespace(ready=True, meta=SimpleNamespace(trained=True))
    req = jobs.MatchRequest(skills=["React", "TypeScript"], category=category, top_k=10)
    return jobs.match_jobs(req, store, FakeNeo4j({"collect(DISTINCT s.name)": rows}))


def test_match_returns_rank_scores_and_no_note_when_overlap(monkeypatch):
    out = _match(monkeypatch, [["React"], ["TypeScript"], ["Go"]], "Frontend")
    assert out["mode"] == "gnn" and out["category_note"] is None
    first = out["jobs"][0]
    assert first["score"] == 1.0 and first["role_fit"] == 0.3 and abs(first["sim"] - 0.9) < 1e-9
    assert [j["job_id"] for j in out["jobs"]] == ["wanted:0", "wanted:1", "wanted:2"]   # 점수 순 유지


def test_match_category_note_when_half_have_no_overlap(monkeypatch):
    out = _match(monkeypatch, [["React"], ["Go"], ["Rust"], ["Java"]], "Security")
    assert "4개 중 3개" in out["category_note"]
    assert len(out["jobs"]) == 4   # 안내만 붙이고 결과는 그대로


def test_match_no_note_without_category(monkeypatch):
    out = _match(monkeypatch, [["Go"], ["Rust"]], None)
    assert out["category_note"] is None


def test_company_list_excludes_pseudo_company():
    for q in (None, "채용"):
        neo = FakeNeo4j({"MATCH": [{"name": "A", "job_count": 3}]})
        company.list_companies(neo4j=neo, q=q, limit=30)
        query, params = neo.calls[0]
        assert "NOT c.name IN $exclude" in query and "원티드_일본 현지 채용" in params["exclude"]


def test_explain_has_no_gnn_score(monkeypatch):
    monkeypatch.setattr(explain, "_get_normalizer", lambda: Norm())
    rows = [{"title": "t", "category": "Backend", "skill": s, "weight": 1.0, "rel_type": "REQUIRES", "importance": 1.0}
            for s in ("Java", "Spring")]
    out = explain.explain_job(explain.ExplainRequest(job_id="wanted:1", skills=["Java"]), FakeNeo4j({"REQUIRES|PREFERS": rows}))
    assert "gnn_score" not in out
    assert out["matched_skills"] == ["Java"] and abs(out["jaccard_score"] - 0.5) < 1e-9


class FakeDriver:
    def __init__(self):
        self.updates = []

    def session(self):
        drv = self

        class S:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def run(self, query, **params):
                if "UNWIND" in query:
                    drv.updates.append(params["records"])
                    return []
                return [{"name": "Python"}, {"name": "Java"}]
        return S()


def test_trends_batch_updates_momentum_and_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(trends, "CACHE_PATH", tmp_path / "trends_cache.json")
    trends._save_cache({"scores": {"Python": 49.0}})
    monkeypatch.setattr(trends, "fetch_trends", lambda skills: {"Python": 59.0, "Java": 30.0})
    drv = FakeDriver()
    trends.run_trends_batch(drv)
    mom = {r["name"]: r["momentum"] for r in drv.updates[0]}
    assert abs(mom["Python"] - 0.2) < 1e-9 and mom["Java"] == 0.0   # (59-49)/(49+1), 이전 값 없으면 0
    assert trends._load_cache()["scores"] == {"Python": 59.0, "Java": 30.0}


def test_trends_batch_keeps_stale_cache_when_fetch_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(trends, "CACHE_PATH", tmp_path / "trends_cache.json")
    trends._save_cache({"scores": {"Python": 49.0}})
    monkeypatch.setattr(trends, "fetch_trends", lambda skills: {})
    drv = FakeDriver()
    trends.run_trends_batch(drv)
    assert drv.updates == [] and trends._load_cache()["scores"] == {"Python": 49.0}
