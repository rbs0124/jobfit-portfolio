"""
국내 base/test 세트 평가 — paper/KR_SETS_EVAL_PREREG_20261022.md 4·5절 그대로.

  python scripts/eval_kr_sets.py            # results/kr_sets/ 에 질의별 결과·요약·CI 저장
  python scripts/eval_kr_sets.py --selftest # 지표 계산 자체 점검

질의 = test 공고의 used tech 스킬 절반(나머지 절반은 숨김), 후보 = base 공고 1,913건.
주 지표 Wrong@10 = 상위 10개 중 같은 직무도 인접 직무도 없는 공고 비율.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import pickle
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from src.common.project_config import PROJECT_ROOT  # noqa: E402
from src.common.skill_vectors import unit_rows  # noqa: E402
from src.eval.baselines import retrieve_v1_keyword  # noqa: E402
from kr_sets_build import build_vocab, get_driver, job_skill_lists, read_set, tech_rows  # noqa: E402

K, N_CAND, SEED, N_BOOT = 10, 50, 42, 10_000
SEEDS = [42, 1, 2]
OUT = PROJECT_ROOT / "results" / "kr_sets"
BK = PROJECT_ROOT / "data" / "backups"
MW = PROJECT_ROOT / "data" / "models_kr"
SBERT_DIR = {"v3": PROJECT_ROOT / "data" / "processed_merged_v3",
             **{g: PROJECT_ROOT / "data" / f"processed_kr_{g}" for g in ("W", "v3W", "W_K", "v3W_K", "W_K1", "v3W_K1")}}
VARIANT = ""   # "K": 사전 등록 9절 조건 K (한영 병합 + 다국어 SBERT), "K1": 한영 병합만


def model_dir(graph: str, model: str, seed: int) -> Path:
    if graph == "v3":
        return BK / {"S2": f"20261007_stage2_S2_seed{seed}", "NM": f"20261008_ablate_NM_seed{seed}",
                     "BCE": f"20261006_merged_v3_seed{seed}"}[model] / "models"
    return MW / f"{graph}_{model}_seed{seed}"


# ── 데이터 ────────────────────────────────────────────────────────────────────

def load_data():
    base, test = read_set("base"), read_set("test")
    base_tech = tech_rows(base["job_skill"])
    test_tech = tech_rows(test["job_skill"])
    _, _, to_canon = build_vocab(base_tech)
    test_sk = job_skill_lists(test_tech, to_canon)   # 숨김 분할은 항상 1차 표준 이름으로 (질의 짝 비교용)
    to_k = lambda s: s  # noqa: E731
    if VARIANT:
        _, _, to_canon_k = build_vocab(base_tech, ko_en=True)
        old2k: dict[str, str] = {}
        for raw in set(base_tech.raw) | set(test_tech.raw):
            o, n = to_canon(raw), to_canon_k(raw)
            if o is not None:
                assert old2k.setdefault(o, n) == n, (raw, o, n)
        to_k = old2k.get
        to_canon = to_canon_k
    base_sk = job_skill_lists(base_tech, to_canon)

    roles = lambda s: {j: set(g) for j, g in s["job_role"].groupby("job_id").role_id}  # noqa: E731
    base_roles, test_roles = roles(base), roles(test)
    pool_ids = sorted(base["jobs"].job_id, key=int)
    company = dict(zip(base["jobs"].job_id, base["jobs"].company_id))
    pool = [{"job_id": j, "used": set(base_sk.get(j, ([], []))[0]), "pref": set(base_sk.get(j, ([], []))[1]),
             "roles": base_roles.get(j, set()), "company": company[j]} for j in pool_ids]
    for p in pool:   # src/eval/baselines.py V1 입력 형식
        p["skills_set"] = p["used"]

    queries = []
    for j in sorted(test["jobs"].job_id, key=int):
        used = test_sk.get(j, ([], []))[0]
        if len(used) < 3:
            continue
        rng = random.Random(f"{SEED}:{j}")
        sh = sorted(used)
        rng.shuffle(sh)
        n_hide = len(sh) // 2
        shown = list(dict.fromkeys(map(to_k, sh[n_hide:])))
        hidden = [s for s in dict.fromkeys(map(to_k, sh[:n_hide])) if s not in shown]
        queries.append({"job_id": j, "shown": shown, "hidden": hidden, "roles": test_roles.get(j, set())})

    # OOV 통계 (test used tech, 출현 기준)
    t_used = test_tech[test_tech.relation == "used"]
    oov = [r for r in t_used.raw if to_canon(r) is None]
    stats = {
        "test_jobs": int(test["jobs"].shape[0]), "queries": len(queries),
        "test_used_tech_occ": int(len(t_used)), "test_used_tech_oov_rate": round(len(oov) / max(1, len(t_used)), 4),
        "test_top_oov": Counter(oov).most_common(20),
        "mean_shown": round(float(np.mean([len(q["shown"]) for q in queries])), 2),
        "mean_hidden": round(float(np.mean([len(q["hidden"]) for q in queries])), 2),
        "pool_jobs": len(pool), "pool_jobs_without_used": sum(1 for p in pool if not p["used"]),
        "query_role_dist": Counter(r for q in queries for r in q["roles"]).most_common(),
    }
    return pool, queries, stats


def role_adjacency(pool) -> dict[str, set]:
    """base 에서 두 직무 공동 공고 ≥3 그리고 작은 쪽 직무 공고 수의 20% 이상이면 인접 (사전 등록 4절)."""
    n = Counter(r for p in pool for r in p["roles"])
    co = Counter(pair for p in pool for pair in itertools.combinations(sorted(p["roles"]), 2))
    adj: dict[str, set] = defaultdict(set)
    for (a, b), c in co.items():
        if c >= 3 and c / min(n[a], n[b]) >= 0.2:
            adj[a].add(b)
            adj[b].add(a)
    return adj


def load_needs() -> dict[str, dict[str, float]]:
    """Neo4j (Role)-[:NEEDS {relation:'used'}]->(Skill) → role_id → {skill: share}."""
    d = get_driver()
    with d.session() as s:
        rows = s.run("MATCH (r:Role)-[e:NEEDS {relation:'used'}]->(s:Skill) "
                     "RETURN r.role_id AS r, s.name AS s, e.share AS share").data()
    d.close()
    needs: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        needs[r["r"]][r["s"]] = float(r["share"])
    if not needs:
        raise RuntimeError("Neo4j 에 NEEDS 엣지가 없음 — scripts/kr_sets_build.py load 먼저")
    return needs


# ── 방법: 각 방법은 (점수 벡터, 후보 마스크 or None) ─────────────────────────────

def rank(scores: np.ndarray, mask: np.ndarray | None, k: int) -> np.ndarray:
    """점수 내림차순, 동점은 풀 순서(job_id 오름차순). mask 밖은 제외."""
    s = scores.astype(np.float64).copy()
    if mask is not None:
        s[~mask] = -np.inf
    order = np.lexsort((np.arange(len(s)), -s))
    if mask is not None:
        order = order[mask[order]]
    return order[:k]


class SkillSpace:
    """스킬 임베딩 공간 하나 (SBERT / GNN / HYB). 공고·질의 = 스킬 단위벡터 평균."""

    def __init__(self, names: list[str], arr: np.ndarray, pool):
        self.idx = {s: i for i, s in enumerate(names)}
        self.unit = unit_rows(arr.astype(np.float32))
        self.P = np.stack([self.vec(p["used"]) for p in pool])

    def vec(self, skills) -> np.ndarray:
        ii = [self.idx[s] for s in skills if s in self.idx]
        if not ii:
            return np.zeros(self.unit.shape[1], dtype=np.float32)
        v = self.unit[ii].mean(0)
        return v / (np.linalg.norm(v) + 1e-9)

    def scores(self, q) -> np.ndarray:
        return self.P @ self.vec(q["shown"])


def jaccard_scores(q, pool) -> np.ndarray:
    u = set(q["shown"])
    return np.array([len(u & p["used"]) / len(u | p["used"]) if (u | p["used"]) else 0.0 for p in pool])


def wjaccard_scores(q, pool) -> np.ndarray:
    """V3: used 1.0 / preferred 0.5 (src/eval/baselines.py retrieve_v3_weighted_jaccard 와 같은 식)."""
    u = set(q["shown"])
    out = []
    for p in pool:
        sw = {**{s: 0.5 for s in p["pref"]}, **{s: 1.0 for s in p["used"]}}
        inter = sum(sw[s] for s in u if s in sw)
        union = sum(sw.values()) + len(u - sw.keys())
        out.append(inter / union if union else 0.0)
    return np.array(out)


def v1_scores(q, pool) -> np.ndarray:
    ids = retrieve_v1_keyword(q["shown"], pool, top_k=len(pool))   # baselines 순위 그대로 → 순위 점수로
    pos = {j: i for i, j in enumerate(ids)}
    return np.array([-pos[p["job_id"]] for p in pool], dtype=np.float64)


def sm(space: SkillSpace):
    return lambda q, pool: (space.scores(q), None)


def sm_rr(space: SkillSpace):
    def f(q, pool):
        mask = np.zeros(len(pool), bool)
        mask[rank(space.scores(q), None, N_CAND)] = True
        return jaccard_scores(q, pool), mask
    return f


def role_probs(shown, needs) -> dict[str, float]:
    """p(r|q) = mean_{s∈q} share(r, s). 질의 스킬이 NEEDS 에 하나도 없으면 전부 0."""
    return {r: sum(m.get(s, 0.0) for s in shown) / len(shown) for r, m in needs.items()}


def with_rd(base_fn, needs):
    """기준 방법 상위 50개 → 0.5·minmax(기준 점수) + 0.5·minmax(직무 적합도) 재정렬."""
    def mm(x):
        lo, hi = x.min(), x.max()
        return (x - lo) / (hi - lo) if hi > lo else np.zeros_like(x)

    def f(q, pool):
        sc, mask = base_fn(q, pool)
        top = rank(sc, mask, N_CAND)
        pr = role_probs(q["shown"], needs)
        aff = np.array([max((pr.get(r, 0.0) for r in pool[i]["roles"]), default=0.0) for i in top])
        final = np.full(len(pool), -np.inf)
        final[top] = 0.5 * mm(sc[top]) + 0.5 * mm(aff)
        m = np.zeros(len(pool), bool)
        m[top] = True
        return final, m
    return f


# ── 지표 ──────────────────────────────────────────────────────────────────────

def ok_roles(q, adj) -> set:
    return q["roles"] | set().union(*(adj.get(r, set()) for r in q["roles"]))


def query_metrics(top, q, pool, adj) -> dict:
    okr = ok_roles(q, adj)
    hidden = set(q["hidden"])
    wrong = sum(1 for i in top if not (pool[i]["roles"] & okr))
    role_hit = [bool(pool[i]["roles"] & q["roles"]) for i in top]
    hit = [bool(pool[i]["roles"] & q["roles"]) and bool(pool[i]["used"] & hidden) for i in top]
    n_rel = sum(1 for p in pool if p["roles"] & q["roles"] and p["used"] & hidden)
    idcg = sum(1 / math.log2(i + 2) for i in range(min(K, n_rel)))
    dcg = sum(1 / math.log2(i + 2) for i, h in enumerate(hit) if h)
    # 직무 투표(상위 10개): 득표 수, 동점은 더 높은 순위에서 먼저 나온 직무
    votes, first = Counter(), {}
    for rk, i in enumerate(top):
        for r in pool[i]["roles"]:
            votes[r] += 1
            first.setdefault(r, rk)
    vote_rank = sorted(votes, key=lambda r: (-votes[r], first[r], r))
    # 숨긴 스킬 Recall@10: 상위 공고의 부족 스킬을 공고 수로 세어 빈도순 10개 (동점: 먼저 나온 순위, 이름)
    shown = set(q["shown"])
    miss, mfirst = Counter(), {}
    for rk, i in enumerate(top):
        for s in pool[i]["used"] - shown:
            miss[s] += 1
            mfirst.setdefault(s, rk)
    rec = sorted(miss, key=lambda s: (-miss[s], mfirst[s], s))[:K]
    is_wrong = [not (pool[i]["roles"] & okr) for i in top]
    return {
        "wrong1": float(sum(is_wrong[:1])), "wrong5": sum(is_wrong[:5]) / 5,
        "first_wrong": float(is_wrong.index(True) + 1 if True in is_wrong else K + 1),
        "skill_rec10": len(set(rec) & hidden) / len(hidden),
        "company_dup": float(len(top) - len({pool[i]["company"] for i in top})),
        "wrong": wrong / K, "fail": float(wrong >= 5), "clean": float(wrong == 0),
        "roleP": sum(role_hit) / K, "hitP": sum(hit) / K, "hitNDCG": dcg / idcg if idcg else 0.0,
        "vote_top1": float(bool(vote_rank) and vote_rank[0] in q["roles"]),
        "vote_hit3": float(bool(set(vote_rank[:3]) & q["roles"])),
    }


def bounds(q, pool, adj) -> dict:
    okr = ok_roles(q, adj)
    n_ok = sum(1 for p in pool if p["roles"] & okr)
    n_rel = sum(1 for p in pool if p["roles"] & q["roles"] and p["used"] & set(q["hidden"]))
    return {"wrong_min": max(0, K - n_ok) / K, "hitP_max": min(K, n_rel) / K}


def boot_ci(d: np.ndarray, rng: np.random.Generator) -> list[float]:
    idx = rng.integers(0, len(d), size=(N_BOOT, len(d)))
    m = d[idx].mean(1)
    return [round(float(d.mean()), 4), round(float(np.percentile(m, 2.5)), 4), round(float(np.percentile(m, 97.5)), 4)]


# ── 실행 ──────────────────────────────────────────────────────────────────────

def build_methods(pool, needs, seed: int) -> dict:
    sbert = {g: (json.load(open(d / "canonical_skills.json", encoding="utf-8")), np.load(d / "skill_embeddings.npy"))
             for g, d in SBERT_DIR.items()}
    sb_v3w = SkillSpace(*sbert["v3W" + (f"_{VARIANT}" if VARIANT else "")], pool)
    m = {
        "V1": lambda q, p: (v1_scores(q, p), None),
        "V2": lambda q, p: (jaccard_scores(q, p), None),
        "V3": lambda q, p: (wjaccard_scores(q, p), None),
        "SBERT_sm": sm(sb_v3w),
    }
    m["V2+RD"] = with_rd(m["V2"], needs)
    m["SBERT_sm+RD"] = with_rd(m["SBERT_sm"], needs)

    def gnn_space(graph, model, hyb):
        d = model_dir(graph, model, seed)
        nid = pickle.load(open(d / "node_id_map.pkl", "rb"))["skill"]
        names = sorted(nid, key=nid.get)
        g = np.load(d / "skill_embeddings_trained.npy")
        assert g.shape[0] == len(names) and names == sbert[graph][0], f"{d}: 스킬 순서 불일치"
        if hyb:
            g = np.hstack([0.5 * unit_rows(sbert[graph][1]), 0.5 * unit_rows(g)])
        return SkillSpace(names, g, pool)

    if not VARIANT:   # v3 단독 모델은 1차 이름 체계라 K 질의에 쓰지 않는다
        bce = gnn_space("v3", "BCE", False)
        m["V4_skillmean_rr[v3]"] = sm_rr(bce)
        m["V4_skillmean_rr[v3]+RD"] = with_rd(m["V4_skillmean_rr[v3]"], needs)
    for graph in ((f"W_{VARIANT}", f"v3W_{VARIANT}") if VARIANT else ("v3", "W", "v3W")):
        if not (model_dir(graph, "S2", seed) / "skill_embeddings_trained.npy").exists():
            print(f"  (건너뜀: {graph} 모델 seed {seed} 없음)")
            continue
        m[f"S2_sm[{graph}]"] = sm(gnn_space(graph, "S2", False))
        m[f"S2HYB_sm[{graph}]"] = sm(gnn_space(graph, "S2", True))
        m[f"S2HYB_sm[{graph}]+RD"] = with_rd(m[f"S2HYB_sm[{graph}]"], needs)
        m[f"NMHYB_sm[{graph}]"] = sm(gnn_space(graph, "NM", True))
    return m


SEED_FREE = {"V1", "V2", "V3", "SBERT_sm", "V2+RD", "SBERT_sm+RD"}
HYPOTHESES = [
    ("H1", "S2HYB_sm[v3W]+RD", "S2HYB_sm[v3W]"),
    ("H2", "S2HYB_sm[v3W]", "S2HYB_sm[W]"),
    ("H3", "S2HYB_sm[v3W]", "S2HYB_sm[v3]"),
    ("H4", "S2HYB_sm[v3W]+RD", "V4_skillmean_rr[v3]"),
    ("H5", "S2HYB_sm[v3W]", "SBERT_sm"),
    ("H6", "S2HYB_sm[v3W]", "NMHYB_sm[v3W]"),
    ("H7", "S2HYB_sm[v3W]+RD", "V1"),
]
HYPOTHESES_K = [
    ("H2K", "S2HYB_sm[v3W_K]", "S2HYB_sm[W_K]"),
    ("H1K", "S2HYB_sm[v3W_K]+RD", "S2HYB_sm[v3W_K]"),
    ("H5K", "S2HYB_sm[v3W_K]", "SBERT_sm"),
    ("H6K", "S2HYB_sm[v3W_K]", "NMHYB_sm[v3W_K]"),
    ("H7K", "S2HYB_sm[v3W_K]+RD", "V1"),
]
H8 = ("H8", "S2HYB_sm[v3W_K]+RD", "S2HYB_sm[v3W]+RD")   # 1차 per_query.jsonl 과 job_id 로 짝 비교
METRICS = ["wrong", "fail", "clean", "roleP", "hitP", "hitNDCG", "vote_top1", "vote_hit3",
           "wrong1", "wrong5", "first_wrong", "skill_rec10", "company_dup"]


def strata(queries, v3_vocab) -> dict[str, dict[str, np.ndarray]]:
    """보조 지표용 질의 묶음 (불리언 마스크)."""
    n = np.array([len(q["shown"]) for q in queries])
    oov = np.array([np.mean([s not in v3_vocab for s in q["shown"]]) for q in queries])
    roles = sorted({r for q in queries for r in q["roles"]}, key=int)
    return {
        "len": {"2": n == 2, "3-4": (n >= 3) & (n <= 4), "5+": n >= 5},
        "v3oov": {"0": oov == 0, "(0,0.5]": (oov > 0) & (oov <= 0.5), ">0.5": oov > 0.5},
        "role": {r: np.array([r in q["roles"] for q in queries]) for r in roles},
    }


def aux_summary(per, tops, queries, pool, v3_vocab, names) -> dict:
    st = strata(queries, v3_vocab)
    out = {"strata_sizes": {g: {k: int(m.sum()) for k, m in d.items()} for g, d in st.items()}, "methods": {}}
    for n in names:
        seeds = [s for s in SEEDS if (n, s) in per]
        w = [per[(n, s)]["wrong"] for s in seeds]
        role_w = {r: round(float(np.mean([x[m].mean() for x in w])), 4) for r, m in st["role"].items()}
        macro = [np.mean([x[m].mean() for r, m in st["role"].items() if m.sum() >= 5]) for x in w]
        cov = [len({j for t in tops[(n, s)] for j in t}) / len(pool) for s in seeds]
        out["methods"][n] = {
            "macro_wrong": {"mean": round(float(np.mean(macro)), 4), "per_seed": [round(float(x), 4) for x in macro]},
            "coverage": {"mean": round(float(np.mean(cov)), 4), "per_seed": [round(x, 4) for x in cov]},
            "wrong_by_len": {k: round(float(np.mean([x[m].mean() for x in w])), 4) for k, m in st["len"].items()},
            "wrong_by_v3oov": {k: round(float(np.mean([x[m].mean() for x in w])), 4) if m.sum() else None
                               for k, m in st["v3oov"].items()},
            "wrong_by_role": role_w,
        }
    return out


def run() -> None:
    global OUT
    if VARIANT:
        OUT = OUT.with_name(f"kr_sets_{VARIANT}")
    OUT.mkdir(parents=True, exist_ok=True)
    pool, queries, stats = load_data()
    adj = role_adjacency(pool)
    needs = load_needs()
    stats["adjacent_role_pairs"] = sum(len(v) for v in adj.values()) // 2
    stats["needs_used_edges"] = sum(len(v) for v in needs.values())
    b = [bounds(q, pool, adj) for q in queries]
    stats["wrong_min_mean"] = round(float(np.mean([x["wrong_min"] for x in b])), 4)
    stats["hitP_max_mean"] = round(float(np.mean([x["hitP_max"] for x in b])), 4)
    stats["queries_empty_shown_in_v3_vocab"] = None  # 아래에서 채움

    # RoleDir 직무 예측 (Neo4j NEEDS, seed 무관)
    rd_top1, rd_hit3 = [], []
    for q in queries:
        pr = role_probs(q["shown"], needs)
        order = sorted(pr, key=lambda r: (-pr[r], r))
        rd_top1.append(float(order[0] in q["roles"]))
        rd_hit3.append(float(bool(set(order[:3]) & q["roles"])))
    stats["roledir_top1"] = round(float(np.mean(rd_top1)), 4)
    stats["roledir_hit3"] = round(float(np.mean(rd_hit3)), 4)
    v3_vocab = set(json.load(open(SBERT_DIR["v3"] / "canonical_skills.json", encoding="utf-8")))
    stats["queries_empty_shown_in_v3_vocab"] = sum(1 for q in queries if not set(q["shown"]) & v3_vocab)
    stats["shown_in_v3_vocab_rate"] = round(float(np.mean([s in v3_vocab for q in queries for s in q["shown"]])), 4)

    per: dict[tuple[str, int], dict[str, np.ndarray]] = {}
    tops: dict[tuple[str, int], list[list[str]]] = {}
    with open(OUT / "per_query.jsonl", "w", encoding="utf-8") as fq:
        for seed in SEEDS:
            print(f"seed {seed}")
            methods = build_methods(pool, needs, seed)
            for name, fn in methods.items():
                if name in SEED_FREE and seed != SEEDS[0]:
                    per[(name, seed)], tops[(name, seed)] = per[(name, SEEDS[0])], tops[(name, SEEDS[0])]
                    continue
                rows, tl = [], []
                for q in queries:
                    sc, mask = fn(q, pool)
                    top = rank(sc, mask, K)
                    r = query_metrics(top, q, pool, adj)
                    rows.append(r)
                    tl.append([pool[i]["job_id"] for i in top])
                    fq.write(json.dumps({"method": name, "seed": seed, "job_id": q["job_id"], **r,
                                         "top10": [pool[i]["job_id"] for i in top]}, ensure_ascii=False) + "\n")
                per[(name, seed)] = {k: np.array([r[k] for r in rows]) for k in METRICS}
                tops[(name, seed)] = tl
                print(f"  {name:28s} wrong={per[(name, seed)]['wrong'].mean():.4f} hitP={per[(name, seed)]['hitP'].mean():.4f}")

    summary: dict = {"stats": stats, "methods": {}, "hypotheses": {}}
    names = sorted({n for n, _ in per}, key=lambda n: list(dict.fromkeys(n for n, _ in per)).index(n))
    for n in names:
        vals = {k: [float(per[(n, s)][k].mean()) for s in SEEDS if (n, s) in per] for k in METRICS}
        summary["methods"][n] = {k: {"mean": round(float(np.mean(v)), 4), "sd": round(float(np.std(v, ddof=1)), 4) if len(v) > 1 else 0.0,
                                     "per_seed": [round(x, 4) for x in v]} for k, v in vals.items()}
    rng = np.random.default_rng(0)
    for h, a, bm in (hyp_variant() if VARIANT else HYPOTHESES):
        res = {}
        for s in SEEDS:
            if (a, s) in per and (bm, s) in per:
                res[s] = {k: boot_ci(per[(a, s)][k] - per[(bm, s)][k], rng) for k in ("wrong", "hitP", "roleP")}
        met = sum(1 for r in res.values() if r["wrong"][2] < 0)
        summary["hypotheses"][h] = {"A": a, "B": bm, "per_seed": res, "seeds_met": met, "n_seeds": len(res),
                                    "verdict": "충족" if met == 3 else "부분 지지" if met == 2 else "지지 안 됨"}
    if VARIANT:
        summary["hypotheses"]["H8" if VARIANT == "K" else "H8" + VARIANT] = cross_run(per, queries, rng)
    summary["aux"] = aux_summary(per, tops, queries, pool, v3_vocab, names)
    json.dump(summary, open(OUT / "summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(summary["hypotheses"], ensure_ascii=False, indent=1)[:3000])


def hyp_variant() -> list:
    """HYPOTHESES_K 의 [v3W_K]/[W_K] 를 현재 변형 이름으로, H2K → H2K1 처럼."""
    return [(h + VARIANT[1:], a.replace("_K]", f"_{VARIANT}]"), b.replace("_K]", f"_{VARIANT}]")) for h, a, b in HYPOTHESES_K]


def cross_run(per, queries, rng) -> dict:
    """H8: K 최종안 vs 1차 최종안. 질의·분할이 같으므로 job_id 로 짝지어 Wrong@10 차이만 본다."""
    h, a, bm = H8
    a = a.replace("_K]", f"_{VARIANT}]")
    first = OUT.with_name("kr_sets") / "per_query.jsonl"
    old: dict[tuple[int, str], float] = {}
    for line in open(first, encoding="utf-8"):
        r = json.loads(line)
        if r["method"] == bm:
            old[(r["seed"], r["job_id"])] = r["wrong"]
    res = {}
    for s in SEEDS:
        if (a, s) in per:
            ob = np.array([old[(s, q["job_id"])] for q in queries])
            res[s] = {"wrong": boot_ci(per[(a, s)]["wrong"] - ob, rng), "B_mean": round(float(ob.mean()), 4)}
    met = sum(1 for r in res.values() if r["wrong"][2] < 0)
    return {"A": a, "B": bm + " (1차)", "per_seed": res, "seeds_met": met, "n_seeds": len(res),
            "verdict": "충족" if met == 3 else "부분 지지" if met == 2 else "지지 안 됨"}


def selftest() -> None:
    pool = [{"job_id": str(i), "used": u, "pref": set(), "roles": r, "company": c} for i, (u, r, c) in enumerate([
        ({"a", "b"}, {"1"}, "x"), ({"c"}, {"2"}, "x"), ({"a"}, {"3"}, "y"), ({"d"}, {"9"}, "z")])]
    adj = {"1": {"2"}, "2": {"1"}}
    q = {"shown": ["a"], "hidden": ["b"], "roles": {"1"}}
    m = query_metrics(np.array([0, 1, 2, 3]), q, pool, adj)
    assert m["wrong"] == 2 / K and m["roleP"] == 1 / K and m["hitP"] == 1 / K and m["hitNDCG"] == 1.0, m
    assert m["vote_top1"] == 1.0
    assert m["wrong1"] == 0 and m["wrong5"] == 2 / 5 and m["first_wrong"] == 3, m
    assert m["skill_rec10"] == 1.0 and m["company_dup"] == 1.0, m
    assert list(rank(np.array([0.5, 0.9, 0.9, 0.1]), None, 3)) == [1, 2, 0]
    assert list(rank(np.array([0.5, 0.9, 0.9, 0.1]), np.array([1, 0, 1, 1], bool), 3)) == [2, 0, 3]
    assert ok_roles(q, adj) == {"1", "2"}
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--variant", choices=["", "K", "K1"], default="")
    a = ap.parse_args()
    VARIANT = a.variant
    selftest() if a.selftest else run()
