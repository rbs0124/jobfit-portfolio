"""커리어 멘토(시장 비교·직군 트렌드·로드맵)가 국내 공고 기준으로 집계되는지 확인 (2026-11-10)."""

from src.api.routers import roadmap
from src.api.routers.jobs import SERVICE_JOB_SOURCE
from src.api.routers.trends import kr_category_skill_freq


class FakeNeo4j:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def run(self, query, **params):
        self.calls.append((query, params))
        return [dict(r) for r in self.rows[: params.get("limit", len(self.rows))]]


def _rows(names):
    return [{"skill": n, "importance_score": 1.0, "cluster_id": 0, "momentum_score": 0.0,
             "category_freq": 0.5} for n in names]


def test_freq_query_filters_domestic_source():
    neo = FakeNeo4j(_rows(["AWS", "Java"]))
    out = kr_category_skill_freq(neo, "Backend", 10)
    _, params = neo.calls[0]
    assert params["src"] == SERVICE_JOB_SOURCE and params["cat"] == "Backend"
    assert [r["skill"] for r in out] == ["AWS", "Java"]


def test_roadmap_gap_uses_category_and_skips_owned(monkeypatch):
    class Norm:
        def normalize_skill_list(self, skills):
            return skills

    class Tasks:
        def add_task(self, fn, *args):
            self.args = args

    monkeypatch.setattr(roadmap, "_get_normalizer", lambda: Norm())
    neo = FakeNeo4j(_rows(["AWS", "Python"] + [f"S{i}" for i in range(30)]))
    tasks = Tasks()
    roadmap.start_roadmap(roadmap.RoadmapRequest(skills=["Python"], category="Backend"), tasks, neo)
    gap = tasks.args[3]
    assert "Python" not in gap and gap[0] == "AWS" and len(gap) == 20
