"""run_phase1.prune_skill_vocab 확인 — 사전/임베딩 행 정렬(C15) 유지 + min_df/불용어 제거.  python tests/test_skill_prune.py"""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_phase1 import prune_skill_vocab  # noqa: E402
from src.phase1.skill_normalizer import SkillNormalizer  # noqa: E402

n = SkillNormalizer()
n.canonical_skills = ["Python", "Coding", "Rare", "SQL"]
n.canonical_embeddings = np.arange(4)[:, None] * np.ones((4, 3))
n.skill_map = {"python": "Python", "coding": "Coding", "rare": "Rare", "sql": "SQL"}
df = pd.DataFrame({
    "canonical_skills": [["Python", "Coding", "SQL"], ["Python", "Rare"], ["SQL", "Coding"]],
    "canonical_preferred_skills": [["Rare"], [], []],
})
stop = Path(tempfile.mkdtemp()) / "stop.json"
stop.write_text(json.dumps({"stoplist": ["coding"]}), encoding="utf-8")

st = prune_skill_vocab(df, n, min_df=2, stoplist_path=str(stop))
assert n.canonical_skills == ["Python", "SQL"], n.canonical_skills
assert n.canonical_embeddings[:, 0].tolist() == [0, 3]          # 임베딩 행이 스킬과 같이 잘림
assert set(n.skill_map.values()) == {"Python", "SQL"}
assert df["canonical_skills"].tolist() == [["Python", "SQL"], ["Python"], ["SQL"]]
assert df["canonical_preferred_skills"].tolist() == [[], [], []]
assert st["canonical_before"] == 4 and st["canonical_after"] == 2
assert prune_skill_vocab(df, n, None, None) == {"enabled": False}  # 기본 꺼짐

from run_phase1 import strip_html  # noqa: E402
assert strip_html("Java . <br><br>Spring&nbsp;Boot <li>AWS</li>") == "Java . Spring Boot AWS"
assert strip_html(float("nan")) != strip_html(float("nan"))       # 결측(NaN)은 그대로 통과
print("OK")
