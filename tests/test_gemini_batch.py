"""Gemini 묶음 호출 로직 점검 (네트워크 없음): 429 분/일 한도 처리, 캐시, 일일 한도 시 중단."""
import pandas as pd

import src.common.gemini_client as G
import src.phase1.skill_extractor as SE


class _Resp:
    def __init__(self, text): self.text = text


def _client(responses):
    class M:
        calls = 0
        def generate_content(self, model, contents):
            M.calls += 1
            r = responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return _Resp(r)
    c = type("C", (), {"models": M()})()
    return c, M


def test_all(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "CACHE_PATH", tmp_path / "c.json")
    monkeypatch.setattr(G, "_cache", None)
    monkeypatch.setenv("GEMINI_MIN_INTERVAL", "0")
    monkeypatch.setattr(G.time, "sleep", lambda s: None)

    # 분당 한도 429 → retryDelay 대기 후 재시도 성공, 결과 캐시
    c, M = _client([Exception("429 RESOURCE_EXHAUSTED PerMinute 'retryDelay': '42s'"), '```json\n{"0": ["Python"], "1": []}\n```'])
    monkeypatch.setattr(G, "_client", c)
    assert SE.extract_batch_with_gemini(["a", "b"], "k") == [["Python"], []]
    assert M.calls == 2
    assert SE.extract_batch_with_gemini(["a", "b"], "k") == [["Python"], []] and M.calls == 2  # 캐시

    # 일일 한도 → 남은 묶음 중단, regex 결과 유지
    monkeypatch.setenv("GEMINI_BATCH", "1")
    long = "x" * 80  # 구분자 없음 + 60자 초과 → 모호
    c, M = _client(['{"0": ["SQL"]}', Exception("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier")])
    monkeypatch.setattr(G, "_client", c)
    df = pd.DataFrame({SE.SKILLS: [long + "1", long + "2", "Java, Go"]})
    out, st = SE.extract_all_skills(df, True, "k")
    m = st["extraction_methods"]
    assert m["regex+gemini"] == 1 and m["gemini_pending"] == 1 and M.calls == 2
    assert out["skill_list"].iloc[0] == ["SQL"]
