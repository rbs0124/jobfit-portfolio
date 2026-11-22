"""2026-11-12 서비스 수정 확인: 추천 점수 필드·직군 필터 안내, 기업 목록 제외, explain 의 gnn_score 제거, 트렌드 배치."""

from types import SimpleNamespace

from src.api.routers import company, explain, jobs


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
    monkeypatch.setattr(jobs, "_role_direction_rerank", lambda s, cands, neo, **k: {j: (1.0 - 0.1 * n, 0.3) for n, (j, _) in enumerate(cands)})
    monkeypatch.setattr(jobs, "_job_skill_index", lambda store, neo: ([], None, None, lambda s: 1.0))
    rows = [{"job_id": j, "title": f"t{j}", "category": category or "Backend", "company": "c", "salary_range": None, "job_skills": sk}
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


def test_match_low_overlap_note_without_category(monkeypatch):
    # 2026-11-19: 직군 없이도 겹침이 적으면 안내 (이전엔 None)
    out = _match(monkeypatch, [["Go"], ["Rust"]], None)
    assert out["category_note"].startswith("공고 중") and "2개 중 2개" in out["category_note"]
    assert _match(monkeypatch, [["React"], ["TypeScript"], ["Go"]], None)["category_note"] is None   # 절반 미만이면 없음


def test_skill_mean_weights():
    import numpy as np
    from src.common.skill_vectors import skill_mean
    unit = np.array([[1.0, 0.0], [0.0, 1.0]])
    s2i = {"Python": 0, "SIEM": 1}
    plain = skill_mean(unit, s2i, ["Python", "SIEM", "모름"])
    assert np.allclose(plain, [2 ** -0.5, 2 ** -0.5])                     # 가중치 없으면 기존 평균 그대로
    w = skill_mean(unit, s2i, ["Python", "SIEM"], weights={"Python": 1.0, "SIEM": 3.0})
    assert w[1] > w[0] and abs(np.linalg.norm(w) - 1) < 1e-6                # 희소 스킬 쪽으로 기움
    assert jobs._idf(1913, 800) < jobs._idf(1913, 20)                        # 흔한 스킬일수록 작음


def test_typo_like_only_for_typos():
    from src.phase1.skill_normalizer import _typo_like
    assert _typo_like("kubernets", "Kubernetes") and _typo_like("LLM Ops", "LLMOps") and _typo_like("tensorflw", "TensorFlow")
    for a, b in [("Communication", "RF communication"), ("Threat Intelligence", "Market intelligence"),
                 ("Burp", "URP"), ("Computer Vision Engineer", "Computer Engineering")]:
        assert not _typo_like(a, b), (a, b)


def test_dedup_reposts_keeps_first():
    js = [{"job_id": "1", "company": "A", "title": "BE"}, {"job_id": "2", "company": "B", "title": "BE"},
          {"job_id": "3", "company": "A", "title": "BE"}]
    assert [j["job_id"] for j in jobs._dedup_reposts(js)] == ["1", "2"]


def test_match_top_k_range():
    import pytest
    from pydantic import ValidationError
    for bad in (0, -1, 51):
        with pytest.raises(ValidationError):
            jobs.MatchRequest(skills=["Java"], top_k=bad)


def test_cold_start_orders_before_limit():
    neo = FakeNeo4j({"overlap": []})
    jobs._cold_start_fallback(["Python"], neo, 10)
    q = neo.calls[0][0]
    assert q.index("ORDER BY overlap DESC, size(job_skills)") < q.index("LIMIT $k")


def test_service_aliases_only_when_enabled(tmp_path):
    import json
    from src.phase1.skill_normalizer import SkillNormalizer
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"aliases": {"모의해킹": "Penetration Testing"}, "ignore": ["communication"],
                             "related": {"Penetration Testing": ["Burp Suite"]}}), encoding="utf-8")
    n = SkillNormalizer()
    n.canonical_skills = ["Penetration Testing", "Burp Suite", "RF communication"]
    assert n.normalize_skill_list(["모의해킹"]) == []            # 평가 쪽(기본 상태)은 그대로
    assert n.normalize_skill_list(["Communication"]) == ["RF communication"]
    n.use_service_aliases(p)
    assert n.normalize_skill_list(["모의해킹", "Communication"]) == ["Penetration Testing"]
    assert n.suggest_skills("모의해킹") == ["Penetration Testing", "Burp Suite"]
    assert n.suggest_skills("모의") == ["Penetration Testing"]     # 별칭 접두어


def test_skill_note_for_few_skills():
    assert "직군을 고르거나" in jobs._skill_note(2, None)        # 직군 없음 → 직군·스킬 추가 권함
    assert "직군" not in jobs._skill_note(1, "Backend")         # 직군 있음 → 스킬 추가만
    assert "인식된 스킬이 없습니다" in jobs._skill_note(0, None)
    assert jobs._skill_note(3, None) is None
    # 2026-11-20: 인식 못 한 입력 이름을 알림 (스킬이 충분해도)
    note = jobs._skill_note(3, None, ["포토샵", "축구"])
    assert note.startswith("인식하지 못해 제외한 스킬: 포토샵, 축구.") and "개뿐" not in note


def test_unrecognized_lists_dropped_inputs():
    class N:
        def normalize_skill_list(self, xs):
            return [x for x in xs if x in {"Python", "파이썬"}]
    assert jobs._unrecognized(["Python", " 포토샵 ", "", "포토샵", "파이썬"], N()) == ["포토샵"]


def test_gap_priority_uses_domestic_stats(monkeypatch):
    from src.common.roadmap_gap import GapStats
    st = GapStats(n_all=100, all_count={"Kotlin": 10, "Go": 50}, n_cat={"Backend": 20},
                  cat_count={"Backend": {"Kotlin": 8, "Go": 10}})
    monkeypatch.setattr(jobs, "get_normalizer", lambda: Norm())
    monkeypatch.setattr(jobs, "cached_gap_stats", lambda neo, rels: st)
    rows = [{"category": "Backend", "skill": s, "importance": 1.0} for s in ("Java", "Kotlin", "Go", "국내전용")]
    out = jobs.gap_analysis(jobs.GapRequest(skills=["Java"], job_id="wanted:1"), None, FakeNeo4j({"job_id": rows}))
    pri = {m["skill"]: m for m in out["missing_skills"]}
    assert abs(pri["Kotlin"]["category_freq"] - 0.4) < 1e-9 and pri["국내전용"]["priority_score"] == 0.0
    assert [m["skill"] for m in out["missing_skills"]][:2] == ["Kotlin", "Go"]   # 0.4·idf(10) > 0.5·idf(50)


def test_match_returns_skill_note(monkeypatch):
    out = _match(monkeypatch, [["React"], ["TypeScript"]], None)   # 요청 스킬 2개
    assert "2개뿐" in out["skill_note"] and len(out["jobs"]) == 2  # 안내만 붙이고 결과는 그대로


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
    out = explain.explain_job(explain.ExplainRequest(job_id="wanted:1", skills=["Java"]), FakeNeo4j({"hits": [], "REQUIRES|PREFERS": rows}))
    assert "gnn_score" not in out
    assert out["matched_skills"] == ["Java"] and abs(out["jaccard_score"] - 0.5) < 1e-9


def test_roadmap_tasks_expire(monkeypatch):
    import time
    from src.api.routers import roadmap
    old = roadmap.new_task()
    roadmap._created[old] -= roadmap.TASK_TTL + 1          # 1시간 넘은 작업
    new = roadmap.new_task()                               # 새 작업을 만들 때 오래된 것은 지워짐
    assert old not in roadmap._jobs and roadmap._jobs[new] == {"status": "pending"}
    assert time.time() - roadmap._created[new] < 5


def test_register_password_min_length():
    import pytest
    from pydantic import ValidationError
    from src.api.models.user import RegisterRequest, LoginRequest
    with pytest.raises(ValidationError):
        RegisterRequest(email="a@example.com", password="short", name="a")
    RegisterRequest(email="a@example.com", password="long-enough", name="a")
    LoginRequest(email="a@example.com", password="x")      # 기존 계정 로그인은 길이 제한 없음


def test_competitor_excludes_self_and_recording_accounts(monkeypatch):
    from src.api.routers import competitor
    monkeypatch.setattr(competitor, "_get_normalizer", lambda: Norm())
    monkeypatch.setattr(competitor, "_requester_id", lambda auth: "me-1" if auth else "")

    class Neo(FakeNeo4j):
        def run(self, query, **params):
            self.calls.append((query, params))
            if "count(u) AS cnt" in query:
                return SimpleNamespace(single=lambda: {"cnt": 6, "sample": 6})
            if "HAS_SKILL" in query:
                return [{"skill": "Java", "user_count": 3, "frequency": 0.5}]
            return []
    neo = Neo({})
    monkeypatch.setattr(competitor, "kr_category_skill_freq", lambda n, c, k: [])
    out = competitor.compare_competitors(competitor.CompetitorRequest(skills=["Java"], category="Backend"), neo, "Bearer t")
    q, p = neo.calls[0]
    assert "u.user_id <> $me" in q and "STARTS WITH 'demo_'" in q and p["me"] == "me-1"
    assert out["source"] == "user_db" and out["sample_users"] == 6


def test_related_edges_links_to_most_shared_job_skill():
    """6번: 관련 스킬은 비슷한 공고에서 가장 많이 함께 나온 공고 스킬과 잇고, count = 그 둘이 함께 나온 공고 수."""
    from src.api.routers.explain import _related_edges

    class Neo:
        def run(self, q, **kw):
            assert kw["m"] == 2 and kw["cat"] == "Backend" and kw["jid"] == "j0"
            return [{"dst": "Redis", "n": 3, "hits": [["Java", "Spring"], ["Java", "AWS"], ["Spring", "Java"]]}]

    assert _related_edges(Neo(), "j0", "Backend", ["Java", "Spring", "AWS"]) == [
        {"src": "Java", "dst": "Redis", "count": 3, "jobs": 3}]


def test_df0_skill_weight_is_median_not_max():
    """국내 공고에 없는 스킬은 가장 희소한 스킬(최대 IDF)이 아니라 중앙값 가중치를 받는다 (2026-11-21 안 E)."""
    from collections import Counter
    from src.api.routers import jobs
    df = Counter({"Java": 5, "Python": 3, "Go": 1})   # 출현 9회
    w = jobs._df0_weight(100, df)
    assert w == sorted([jobs._idf(100, 5)] * 5 + [jobs._idf(100, 3)] * 3 + [jobs._idf(100, 1)])[4]
    assert jobs._idf(100, 5) <= w < jobs._idf(100, 0)


def test_coverage_weighted_and_skips_rare_skills():
    """커버리지 = 보유율 가중, 동료 1명만 가진 스킬·공고 10% 미만 스킬은 빼고 계산 (2026-11-22)."""
    from src.api.routers.competitor import _coverage
    peers = [{"skill": "React", "user_count": 6, "frequency": 1.0},
             {"skill": "TypeScript", "user_count": 3, "frequency": 0.5},
             {"skill": "Rare", "user_count": 1, "frequency": 0.17}]
    assert _coverage(peers, {"React"}, "user_db") == (round(1.0 / 1.5 * 100, 1), ["React", "TypeScript"], "동료 2명 이상이 가진 스킬")
    assert _coverage(peers, {"Rare"}, "user_db")[0] == 0.0          # 소수 스킬은 커버리지에 안 들어감
    market = [{"skill": "Python", "frequency": 0.4}, {"skill": "Tail", "frequency": 0.05}]
    assert _coverage(market, {"Python"}, "market_average")[:2] == (100.0, ["Python"])
    assert _coverage([{"skill": "X", "user_count": 1, "frequency": 0.2}], {"X"}, "user_db") == (100.0, ["X"], "동료 상위 스킬")  # 기준 넘는 게 없으면 전체로
