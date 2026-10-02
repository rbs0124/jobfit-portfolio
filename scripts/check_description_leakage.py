"""
v0.2: Job 피처(description TF-IDF)에 정답 스킬명이 그대로 들어있는지 측정 (타깃 누수 점검).

  python scripts/check_description_leakage.py

출력: 공고 description 에 그 공고의 canonical 스킬이 단어 단위로 등장하는 비율 (소스별).
비율이 높으면(예: 0.3 이상) 검증 공고의 Job 피처가 정답을 품고 있다는 뜻 →
data_builder 에서 description 의 스킬 토큰 마스킹 필요.
"""
import pickle
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common.project_config import get_processed_dir  # noqa: E402

df = pickle.load(open(get_processed_dir() / "jobs_phase1.pkl", "rb"))
desc_col = next((c for c in df.columns if c.lower() in ("job_description", "description")), None)
if desc_col is None:
    raise SystemExit(f"description 컬럼 없음: {list(df.columns)}")
src_col = df["source"] if "source" in df.columns else ["kaggle"] * len(df)

cache: dict = {}
hit, tot = defaultdict(int), defaultdict(int)
for d, sk, src in zip(df[desc_col].astype(str).str.lower(), df["canonical_skills"], src_col):
    for s in sk:
        p = cache.get(s)
        if p is None:
            p = cache[s] = re.compile(r"(?<![a-z0-9+#.])" + re.escape(s.lower()) + r"(?![a-z0-9+#])")
        tot[src] += 1
        hit[src] += bool(p.search(d))
for src in sorted(tot):
    r = hit[src] / max(tot[src], 1)
    flag = "  ← 누수 의심 (마스킹 필요)" if r >= 0.3 else ""
    print(f"{src:10s} 스킬 {tot[src]:>9,}개 중 description 등장 {hit[src]:>9,}개 = {r:.3f}{flag}")
