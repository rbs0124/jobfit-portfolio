"""
로드맵에 넣을 기술 고르기 — 서비스(src/api/routers/roadmap.py)와 검증(scripts/eval_roadmap_gap.py)이 같은 함수를 쓴다.
docs/ROADMAP_PLAN_20261119.md 1절.

  지금 방식(freq): 국내 해당 직군 공고의 필수 기술 등장 비율 상위 k개 (보유 제외)
  대안(lift):     점수 = 직군 내 비율 × ln(1 + 특이도), 특이도 = 직군 내 비율 / 국내 전체 비율.
                  특이도 < 1 이거나 직군 공고 3건 미만이면 제외, 협업 도구 제외,
                  기본기(국내 전체 비율 ≥ 10% 이고 직군 내 비율 ≥ 10%)를 최대 n_basics 개 앞에 보장.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

TOOLS = {"slack", "jira", "confluence", "notion", "google workspace", "office 365", "microsoft office", "teams"}
BASIC_MIN_ALL, BASIC_MIN_CAT, MIN_JOBS = 0.10, 0.10, 3


@dataclass
class GapStats:
    n_all: int                          # 국내 공고 수
    all_count: dict[str, int]           # 기술 → 국내 공고 수
    n_cat: dict[str, int]               # 직군 → 공고 수
    cat_count: dict[str, dict[str, int]]  # 직군 → 기술 → 공고 수


RELS = {"REQUIRES", "REQUIRES|PREFERS"}   # Cypher 에 문자열로 넣으므로 이 둘만 허용
_CACHE: dict[str, GapStats] = {}


def load_gap_stats(neo4j, source: str = "wanted", rels: str = "REQUIRES") -> GapStats:
    """Neo4j 국내 공고로 집계. rels='REQUIRES' 는 trends.kr_category_skill_freq 와 같은 기준,
    'REQUIRES|PREFERS' 는 공고 Gap 분석용(부족 스킬에 우대 스킬도 들어감)."""
    assert rels in RELS, rels
    n_all = neo4j.run("MATCH (j:Job {source: $src}) RETURN count(j) AS n", src=source).single()["n"]
    all_count = {r["s"]: r["c"] for r in neo4j.run(
        f"MATCH (j:Job {{source: $src}})-[:{rels}]->(k:Skill) RETURN k.name AS s, count(DISTINCT j) AS c", src=source)}
    n_cat = {r["cat"]: r["n"] for r in neo4j.run(
        "MATCH (j:Job {source: $src}) RETURN j.category AS cat, count(j) AS n", src=source)}
    cat_count: dict[str, dict[str, int]] = {}
    for r in neo4j.run(f"MATCH (j:Job {{source: $src}})-[:{rels}]->(k:Skill) "
                       "RETURN j.category AS cat, k.name AS s, count(DISTINCT j) AS c", src=source):
        cat_count.setdefault(r["cat"], {})[r["s"]] = r["c"]
    return GapStats(n_all, all_count, n_cat, cat_count)


def cached_gap_stats(neo4j, rels: str = "REQUIRES") -> GapStats:
    """서비스용: 첫 요청 때 한 번 집계 (그래프·직군이 바뀌면 서버 재시작 — jobs._job_skill_index 와 같은 성질)."""
    if rels not in _CACHE:
        _CACHE[rels] = load_gap_stats(neo4j, rels=rels)
    return _CACHE[rels]


def lift(st: GapStats, cat: str, skill: str) -> float:
    c = st.cat_count.get(cat, {}).get(skill, 0)
    return (c / st.n_cat[cat]) / (st.all_count[skill] / st.n_all) if c else 0.0


def gap_freq(st: GapStats, cat: str, owned: set[str], k: int = 20) -> list[str]:
    """지금 방식 (2026-11-10~): 직군 내 비율순, 동점은 이름순."""
    cc = st.cat_count.get(cat, {})
    return [s for s in sorted(cc, key=lambda s: (-cc[s], s)) if s not in owned][:k]


def gap_lift(st: GapStats, cat: str, owned: set[str], k: int = 20, n_basics: int = 3) -> list[str]:
    """대안: 기본기 최대 n_basics 개(국내 전체에서 많이 나오는 순) + 나머지는 비율 × ln(1+특이도) 순."""
    cc, n = st.cat_count.get(cat, {}), st.n_cat.get(cat, 0)
    if not n:
        return []
    ok = [s for s in cc if s not in owned and s.lower() not in TOOLS]
    basics = sorted((s for s in ok if st.all_count[s] / st.n_all >= BASIC_MIN_ALL and cc[s] / n >= BASIC_MIN_CAT),
                    key=lambda s: (-st.all_count[s], s))[:n_basics]
    score = {s: cc[s] / n * math.log(1 + lift(st, cat, s)) for s in ok
             if cc[s] >= MIN_JOBS and lift(st, cat, s) >= 1.0 and s not in basics}
    return (basics + sorted(score, key=lambda s: (-score[s], s)))[:k]
