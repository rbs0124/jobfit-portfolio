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
EDGES = {("Java", "Spring Boot"): (0.6243, "cooccurrence"), ("Java", "Node.js"): (0.5, "llm")}


def _explain():
    return roadmap._generate_explanation(ORDER, ["Python"], None, STEPS, EDGES)


def test_reason_is_rule_based_with_cooccurrence_ratio(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    out = _explain()
    assert out.startswith("순서 요약\nJava → Spring Boot → Node.js (총 3개")
    assert "- Spring Boot: Java 다음 (Spring Boot 요구 공고의 62%가 Java도 요구)" in out
    assert "- Node.js: Java 다음" in out and "50%" not in out   # 통계가 아닌(보강) 관계는 비율 없이
    assert "학습 방법" in out and "Python" in out              # 키 없으면 학습 팁도 규칙 문장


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
    assert time.time() - t < 0.9 and "학습 방법" in out and "62%" in out
