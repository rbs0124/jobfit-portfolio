"""
서비스 재정렬 수정안 탐색 비교 — paper/KR_SETS_EVAL_PREREG_20261022.md 9절 2026-11-19 항목 그대로.

  python scripts/eval_rank_tweaks.py     # results/kr_sets_tweaks/summary.json

A 1차 최종안(S2HYB[v3W]+RD) / B 희소성(IDF) 가중 질의 / C 겹치는 스킬 수 반영 / D = B + C.
질의·풀·지표·bootstrap 은 scripts/eval_kr_sets.py 함수를 그대로 쓴다. A 가 1차 결과를 재현하는지 먼저 확인한다.
"""
from __future__ import annotations

import json
import math
import pickle
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_kr_sets as E  # noqa: E402
from kr_sets_build import read_set  # noqa: E402
from src.common.skill_vectors import unit_rows  # noqa: E402

OUT = E.PROJECT_ROOT / "results" / "kr_sets_tweaks"
SEC_ROLES = {"보안 엔지니어", "정보보호 담당자", "모의해킹/취약점 진단", "정보보호 컨설팅", "보안관제", "개인정보 담당자", "CISO/CPO"}
VARIANTS = {"A": (False, False), "B": (True, False), "C": (False, True), "D": (True, True)}   # (idf, overlap)
METRICS = ["wrong", "hitP", "roleP", "clean", "skill_rec10"]


def mm(x: np.ndarray) -> np.ndarray:
    lo, hi = x.min(), x.max()
    return (x - lo) / (hi - lo) if hi > lo else np.zeros_like(x)


def hyb_space(seed: int, pool) -> E.SkillSpace:
    """eval_kr_sets.build_methods 의 gnn_space('v3W', 'S2', hyb=True) 와 같은 공간."""
    sd = E.SBERT_DIR["v3W"]
    s_names = json.load(open(sd / "canonical_skills.json", encoding="utf-8"))
    s_arr = np.load(sd / "skill_embeddings.npy")
    d = E.model_dir("v3W", "S2", seed)
    nid = pickle.load(open(d / "node_id_map.pkl", "rb"))["skill"]
    names = sorted(nid, key=nid.get)
    g = np.load(d / "skill_embeddings_trained.npy")
    assert g.shape[0] == len(names) and names == s_names, f"{d}: 스킬 순서 불일치"
    return E.SkillSpace(names, np.hstack([0.5 * unit_rows(s_arr), 0.5 * unit_rows(g)]), pool)


def make_method(space: E.SkillSpace, needs, pool, idf, use_idf: bool, use_overlap: bool):
    def qvec(shown):
        ii = [(space.idx[s], idf(s) if use_idf else 1.0) for s in shown if s in space.idx]
        if not ii:
            return np.zeros(space.unit.shape[1], dtype=np.float32)
        v = sum(w * space.unit[i] for i, w in ii)
        return v / (np.linalg.norm(v) + 1e-9)

    def f(q):
        shown = q["shown"]
        sc = space.P @ qvec(shown)
        top = E.rank(sc, None, E.N_CAND)
        w = {s: (idf(s) if use_idf else 1.0) for s in shown}
        tw = sum(w.values())
        pr = {r: sum(w[s] * m.get(s, 0.0) for s in shown) / tw for r, m in needs.items()}
        aff = np.array([max((pr.get(r, 0.0) for r in pool[i]["roles"]), default=0.0) for i in top])
        parts = [mm(sc[top]), mm(aff)]
        if use_overlap:
            parts.append(mm(np.array([float(len(set(shown) & pool[i]["used"])) for i in top])))
        final = np.full(len(pool), -np.inf)
        final[top] = sum(parts) / len(parts)
        return E.rank(final, None, E.K)
    return f


def oov_capped_idf(idf, df: Counter):
    """2026-11-21 안 E: 국내 공고에 한 번도 없는 스킬(df=0)은 최대 IDF 대신 '국내 공고 스킬 출현 기준 IDF 중앙값'.
    (B 는 df=0 이면 가장 희소한 스킬로 보아 질의 방향을 그 스킬이 좌우함.)"""
    occ = sorted(idf(s) for s, c in df.items() for _ in range(c))
    median = occ[len(occ) // 2]
    return (lambda s: idf(s) if df.get(s, 0) > 0 else median), median


def main_oov() -> None:
    """안 E vs B (결과 보기 전에 정한 기준: seed 3개 모두 E−B Wrong@10 CI 상한 < .005, HitP@10 CI 하한 > −.005 → 채택)."""
    out_dir = E.PROJECT_ROOT / "results" / "kr_sets_tweaks_oov"
    out_dir.mkdir(parents=True, exist_ok=True)
    pool, queries, _ = E.load_data()
    adj, needs = E.role_adjacency(pool), E.load_needs()
    df = Counter(s for p in pool for s in p["used"])
    idf = lambda s: math.log((1 + len(pool)) / (1 + df.get(s, 0))) + 1.0  # noqa: E731
    idf_e, median = oov_capped_idf(idf, df)
    has0 = np.array([any(df.get(s, 0) == 0 for s in q["shown"]) for q in queries])
    per = {}
    for seed in E.SEEDS:
        space = hyb_space(seed, pool)
        for v, fn in (("B", idf), ("E", idf_e)):
            f = make_method(space, needs, pool, fn, True, False)
            rows = [E.query_metrics(f(q), q, pool, adj) for q in queries]
            per[(v, seed)] = {k: np.array([r[k] for r in rows]) for k in METRICS}
            print(f"seed {seed} {v}: wrong={per[(v, seed)]['wrong'].mean():.4f} hitP={per[(v, seed)]['hitP'].mean():.4f}", flush=True)
    b_ref = json.load(open(OUT / "summary.json", encoding="utf-8"))["methods"]["B"]["wrong"]
    rng = np.random.default_rng(0)
    out = {"queries": len(queries), "queries_with_df0_skill": int(has0.sum()), "median_idf_used_for_df0": round(median, 4),
           "B_reproduces_appendix_T": round(float(np.mean([per[("B", s)]["wrong"].mean() for s in E.SEEDS])), 4) == b_ref,
           "methods": {}, "E_vs_B": {}}
    for v in ("B", "E"):
        out["methods"][v] = {**{k: round(float(np.mean([per[(v, s)][k].mean() for s in E.SEEDS])), 4) for k in METRICS},
                             "wrong_df0_queries": round(float(np.mean([per[(v, s)]["wrong"][has0].mean() for s in E.SEEDS])), 4)}
    res = {s: {k: E.boot_ci(per[("E", s)][k] - per[("B", s)][k], rng) for k in ("wrong", "hitP")} for s in E.SEEDS}
    out["E_vs_B"] = {"per_seed": res, "adopt": all(r["wrong"][2] < 0.005 and r["hitP"][1] > -0.005 for r in res.values())}
    json.dump(out, open(out_dir / "summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pool, queries, _ = E.load_data()
    adj, needs = E.role_adjacency(pool), E.load_needs()
    n_pool = len(pool)
    df = Counter(s for p in pool for s in p["used"])
    idf = lambda s: math.log((1 + n_pool) / (1 + df.get(s, 0))) + 1.0  # noqa: E731

    roles = read_set("base")["roles"]
    sec_ids = {str(r) for r, n in zip(roles.role_id, roles.name) if n in SEC_ROLES}
    is_sec = np.array([bool({str(r) for r in q["roles"]} & sec_ids) for q in queries])
    is_len2 = np.array([len(q["shown"]) == 2 for q in queries])

    per: dict[tuple[str, int], dict[str, np.ndarray]] = {}
    for seed in E.SEEDS:
        space = hyb_space(seed, pool)
        for v, (ui, uo) in VARIANTS.items():
            f = make_method(space, needs, pool, idf, ui, uo)
            rows = [E.query_metrics(f(q), q, pool, adj) for q in queries]
            per[(v, seed)] = {k: np.array([r[k] for r in rows]) for k in METRICS}
            print(f"seed {seed} {v}: wrong={per[(v, seed)]['wrong'].mean():.4f} hitP={per[(v, seed)]['hitP'].mean():.4f}", flush=True)

    # A 가 1차 결과(S2HYB_sm[v3W]+RD)를 재현하는지
    first = json.load(open(E.OUT / "summary.json", encoding="utf-8"))["methods"]["S2HYB_sm[v3W]+RD"]["wrong"]["per_seed"]
    repro = [round(float(per[("A", s)]["wrong"].mean()), 4) for s in E.SEEDS]
    assert repro == first, f"A 재현 실패: {repro} vs 1차 {first}"

    rng = np.random.default_rng(0)
    out = {"queries": len(queries), "security_queries": int(is_sec.sum()), "len2_queries": int(is_len2.sum()),
           "A_reproduces_first_run": repro, "methods": {}, "vs_A": {}}
    for v in VARIANTS:
        out["methods"][v] = {
            **{k: round(float(np.mean([per[(v, s)][k].mean() for s in E.SEEDS])), 4) for k in METRICS},
            "wrong_security": round(float(np.mean([per[(v, s)]["wrong"][is_sec].mean() for s in E.SEEDS])), 4),
            "wrong_len2": round(float(np.mean([per[(v, s)]["wrong"][is_len2].mean() for s in E.SEEDS])), 4),
        }
    for v in ("B", "C", "D"):
        res = {s: {k: E.boot_ci(per[(v, s)][k] - per[("A", s)][k], rng) for k in ("wrong", "hitP")} for s in E.SEEDS}
        noninf = all(r["wrong"][2] < 0.005 and r["hitP"][1] > -0.005 for r in res.values())
        out["vs_A"][v] = {"per_seed": res, "non_inferior": noninf,
                          "better_on_security": out["methods"][v]["wrong_security"] < out["methods"]["A"]["wrong_security"]}
    ok = [v for v, r in out["vs_A"].items() if r["non_inferior"] and r["better_on_security"]]
    out["chosen"] = min(ok, key=lambda v: out["methods"][v]["wrong"]) if ok else "A"
    json.dump(out, open(OUT / "summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main_oov() if "--oov" in sys.argv else main()
