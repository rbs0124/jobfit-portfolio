"""로드맵 설명: NVIDIA API 응답 사용, 키 없음·시간 초과면 규칙 기반 문장 (2026-11-12). 실제 API 는 부르지 않는다."""

import io
import json
import time
import urllib.request

from src.api.routers import roadmap

STEPS = [{"step": 1, "skill": "Java", "prerequisites": []}, {"step": 2, "skill": "Spring Boot", "prerequisites": ["Java"]}]


def _explain():
    return roadmap._generate_explanation(["Java", "Spring Boot"], ["Python"], None, STEPS)


def test_uses_nvidia_response(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"], seen["auth"], seen["body"] = req.full_url, req.headers["Authorization"], json.loads(req.data)
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "# 제목\n **LLM** 설명 "}}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert _explain() == "제목\n LLM 설명"   # 마크다운 기호 제거
    assert seen["url"].startswith("https://integrate.api.nvidia.com/") and seen["auth"] == "Bearer test-key"
    assert "Java" in seen["body"]["messages"][0]["content"]


def test_no_key_uses_fallback(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    assert "Java" in _explain() and "LLM" not in _explain()


def test_timeout_uses_fallback(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    monkeypatch.setenv("NVIDIA_TIMEOUT", "0.2")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: time.sleep(1))
    t = time.time()
    out = _explain()
    assert time.time() - t < 0.9 and "Java" in out   # 제한 시간에 끊고 규칙 기반 문장
