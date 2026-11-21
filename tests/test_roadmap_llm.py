"""로드맵 설명 (2026-11-12): 순서·근거는 그래프 규칙 문장, 학습 팁만 LLM(NVIDIA, temperature 0 + 고정 seed).
키 없음·시간 초과면 학습 팁도 규칙 문장. 실제 API 는 부르지 않는다."""

import io
import json
import time
import urllib.request

from src.api.routers import roadmap

ORDER = ["Java", "Spring Boot", "Node.js"]
STEPS = [{"step": 1, "skill": "Java", "prerequisites": []},
         {"step": 2, "skill": "Spring Boot", "prerequisites": ["Java"]},
         {"step": 3, "skill": "Node.js", "prerequisites": ["Java"]}]
# 2026-11-19: 선수 관계 = config/roadmap_prereq.csv (이유, 출처)
EDGES = {("Java", "Spring Boot"): ("Spring Boot는 Java 프레임워크", "manual+wikidata"), ("Java", "Node.js"): ("", "manual")}


def _explain():
    return roadmap._generate_explanation(ORDER, ["Python"], None, STEPS, EDGES)


def test_reason_is_rule_based_with_relation_reason(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    out = _explain()
    assert out.startswith("순서 요약\nJava → Spring Boot → Node.js (총 3개")
    assert "- Spring Boot: Java 다음 (Spring Boot는 Java 프레임워크)" in out
    assert "- Node.js: Java 다음\n" in out + "\n"                 # 이유가 비면 괄호 없이
    assert "함께 요구되는 통계" not in out                          # 동시출현 통계를 선수 근거로 쓰지 않음
    assert "학습 방법" in out and "Python" in out              # 키 없으면 학습 팁도 규칙 문장


def test_order_basis_follows_caller(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    basis = "이 공고의 필수 스킬을 먼저, 그다음 국내 공고에 많이 나오는 순서"
    out = roadmap._generate_explanation(ORDER, ["Python"], "j1", STEPS, EDGES, basis)
    assert f"정리되지 않은 기술은 {basis}로 두었습니다." in out and "그 직군" not in out


def test_roadmap_prereq_csv_is_acyclic_and_orders_by_list():
    import networkx as nx
    rel = roadmap._roadmap_prereq()
    assert len(rel) >= 90 and nx.is_directed_acyclic_graph(nx.DiGraph(list(rel)))
    assert ("JavaScript", "React") in rel and ("Java", "TypeScript") not in rel and ("Python", "AWS") not in rel
    gap = ["React", "AWS", "JavaScript", "Python"]            # 묶음은 가장 앞 구성원 자리, 관계 없는 것끼리는 목록 순서
    assert roadmap._group_order(gap, [e for e in rel if e[0] in gap and e[1] in gap]) == \
        [["JavaScript", "React"], ["AWS"], ["Python"]]


def test_group_order_caps_size_and_keeps_prereq_order():
    chain = [("a", "b"), ("b", "c"), ("c", "d"), ("d", "e")]
    groups = roadmap._group_order(["e", "d", "c", "b", "a"], chain, cap=4)
    assert max(map(len, groups)) <= 4 and [s for g in groups for s in g] == ["a", "b", "c", "d", "e"]
    # x·z 를 먼저 묶으면 {x,z} → y → {x,z} 사이클 → 건너뛰고 다음 관계 y·z 를 묶음
    assert roadmap._group_order(["x", "z", "y"], [("x", "y"), ("y", "z"), ("x", "z")], cap=2) == [["x"], ["y", "z"]]


def test_llm_writes_only_tips_with_fixed_seed(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    monkeypatch.delenv("NVIDIA_SEED", raising=False)
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"], seen["auth"], seen["body"] = req.full_url, req.headers["Authorization"], json.loads(req.data)
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "# 3) 학습 방법\n1) **LLM** 팁 "}}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    out = _explain()
    assert "왜 이 순서인가" in out and out.endswith("\n\n학습 방법\nLLM 팁")   # 규칙 문장 + LLM 팁, 마크다운·번호 제거
    body = seen["body"]
    assert seen["url"].startswith("https://integrate.api.nvidia.com/") and seen["auth"] == "Bearer test-key"
    assert body["temperature"] == 0 and body["seed"] == 1112
    assert "선행 관계의 이유는 이미 따로 설명했으므로 쓰지 마세요" in body["messages"][0]["content"]


def test_timeout_uses_rule_tips(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    monkeypatch.setenv("NVIDIA_TIMEOUT", "0.2")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: time.sleep(1))
    t = time.time()
    out = _explain()
    assert time.time() - t < 0.9 and "학습 방법" in out and "Java 프레임워크" in out
