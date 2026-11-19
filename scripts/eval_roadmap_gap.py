"""
로드맵 기술 고르기 검증 — docs/ROADMAP_PLAN_20261119.md 1.3절 기준 그대로.

  python scripts/eval_roadmap_gap.py    # results/roadmap_gap/summary.json

test 공고(질의 836건, eval_kr_sets.py 숨김 분할 그대로)의 보이는 기술 = 보유, 숨긴 기술 = 정답.
직군은 test 공고 제목·직무 라벨로 scripts/kr_recategorize.classify_kr (Unknown 제외).
지표: 로드맵 상위 10·20개 중 숨긴 기술 비율(Recall@10/20), 로드맵 안 특이도 < 1 기술 비율.
채택: Recall@20 차이(대안 − 지금) 95% CI 하한 > −.01 그리고 특이도 < 1 비율 감소 → 그중 Recall@20 최고인 n_basics.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_kr_sets as E  # noqa: E402
from kr_recategorize import classify_kr  # noqa: E402
from kr_sets_build import get_driver, read_set  # noqa: E402
from src.common.roadmap_gap import gap_freq, gap_lift, lift, load_gap_stats  # noqa: E402
from src.phase1.categorizer import load_rules  # noqa: E402

OUT = E.PROJECT_ROOT / "results" / "roadmap_gap"
N_BASICS = (0, 3, 5)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    _, queries, _ = E.load_data()
    test = read_set("test")
    title = dict(zip(test["jobs"].job_id.astype(str), test["jobs"].title))
    rname = dict(zip(test["roles"].role_id.astype(str), test["roles"].name))
    rules = load_rules()
    d = get_driver()
    with d.session() as s:
        st = load_gap_stats(s)
    d.close()

    rows = []
    for q in queries:
        roles = " | ".join(sorted(rname.get(str(r), "") for r in q["roles"]))
        cat = classify_kr(title[str(q["job_id"])], roles, rules, ",".join(q["shown"] + q["hidden"]))
        if cat == "Unknown" or cat not in st.n_cat:
            continue
        rows.append((q, cat))

    methods = {"freq": lambda q, c: gap_freq(st, c, set(q["shown"]))}
    for nb in N_BASICS:
        methods[f"lift_b{nb}"] = lambda q, c, nb=nb: gap_lift(st, c, set(q["shown"]), n_basics=nb)

    per = {m: {"r10": [], "r20": [], "off": []} for m in methods}
    for q, cat in rows:
        hid = set(q["hidden"])
        for m, f in methods.items():
            g = f(q, cat)
            per[m]["r10"].append(len(set(g[:10]) & hid) / len(hid))
            per[m]["r20"].append(len(set(g[:20]) & hid) / len(hid))
            per[m]["off"].append(sum(lift(st, cat, x) < 1 for x in g) / max(1, len(g)))
    per = {m: {k: np.array(v) for k, v in d_.items()} for m, d_ in per.items()}

    rng = np.random.default_rng(0)
    out = {"queries": len(rows), "by_category": dict(Counter(c for _, c in rows).most_common()), "methods": {}, "vs_freq": {}}
    for m, v in per.items():
        out["methods"][m] = {k: round(float(x.mean()), 4) for k, x in v.items()}
    for m in methods:
        if m == "freq":
            continue
        r20 = E.boot_ci(per[m]["r20"] - per["freq"]["r20"], rng)
        r10 = E.boot_ci(per[m]["r10"] - per["freq"]["r10"], rng)
        ok = r20[1] > -0.01 and out["methods"][m]["off"] < out["methods"]["freq"]["off"]
        out["vs_freq"][m] = {"recall20_diff": r20, "recall10_diff": r10, "accept": ok}
    acc = [m for m, r in out["vs_freq"].items() if r["accept"]]
    out["chosen"] = max(acc, key=lambda m: out["methods"][m]["r20"]) if acc else "freq"
    json.dump(out, open(OUT / "summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
