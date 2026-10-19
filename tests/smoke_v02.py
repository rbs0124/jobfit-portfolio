"""
v0.2 스모크 테스트 — Neo4j 없이 가짜 그래프로 Phase4(data_builder → train → save_artifacts) + 평가까지
한 번에 돌려서 코드가 깨지지 않았는지 확인한다. torch / torch_geometric 이 설치된 .venv 에서 실행.

  .venv\\Scripts\\activate
  python tests/smoke_v02.py

실제 data/ · models/ 는 건드리지 않는다 (임시 폴더 사용). 약 1~2분.
마지막 줄이 "SMOKE OK" 면 통과.
"""
import json
import os
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jobfit_smoke_"))
os.environ.pop("JOBFIT_GROUP_MODE", None)  # 사용자 셸 설정과 무관하게 auto 로 테스트
os.environ["JOBFIT_PROCESSED_DIR"] = str(TMP / "processed")
os.environ["JOBFIT_MODELS_DIR"] = str(TMP / "models")
(TMP / "processed").mkdir()
(TMP / "models").mkdir()

import numpy as np  # noqa: E402

# ── 가짜 데이터 ────────────────────────────────────────────────────────────
rng = random.Random(0)
SKILLS = ["React", "JavaScript", "CSS", "TypeScript", "HTML", "Java", "Spring Boot", "SQL", "Python", "Django",
          "Docker", "Kubernetes", "AWS", "Terraform", "Jenkins", "Tableau", "Spark", "Airflow", "Android", "Kotlin"]
TEMPLATES = [
    ("Frontend", "Front-End Developer", ["React", "JavaScript", "CSS"]),
    ("Frontend", "UI Developer", ["HTML", "CSS", "JavaScript"]),
    ("Frontend", "React Developer", ["React", "TypeScript", "JavaScript"]),
    ("Backend", "Java Developer", ["Java", "Spring Boot", "SQL"]),
    ("Backend", "Python Developer", ["Python", "Django", "SQL"]),
    ("Backend", "Backend Engineer", ["Java", "SQL", "Docker"]),
    ("DevOps", "DevOps Engineer", ["Docker", "Kubernetes", "Jenkins"]),
    ("DevOps", "Cloud Engineer", ["AWS", "Terraform", "Docker"]),
    ("Data", "Data Analyst", ["SQL", "Tableau", "Python"]),
    ("Data", "Data Engineer", ["SQL", "Spark", "Airflow", "Python"]),
    ("Mobile", "Android Developer", ["Android", "Kotlin", "Java"]),
    ("Mobile", "Mobile Engineer", ["Android", "Kotlin"]),
]
COMPANIES = [f"Co{i}" for i in range(15)]
jobs, edges = [], []
jid = 0
for cat, title, sk in TEMPLATES:
    for _ in range(rng.randint(15, 30)):
        jid += 1
        j = {"job_id": f"{jid:05d}", "title": title, "description": f"{title} role at company",
             "category": cat, "company": rng.choice(COMPANIES), "source": "kaggle"}
        jobs.append(j)
        edges += [{"job_id": j["job_id"], "skill": s} for s in sk]
# 실데이터 흉내 (company × title 그룹)
for i in range(60):
    cat, title, sk = rng.choice(TEMPLATES)
    sk = sorted(set(sk[:-1] + [rng.choice(SKILLS)]))
    j = {"job_id": f"naukri:{i}", "title": title, "description": "real posting", "category": cat,
         "company": rng.choice(COMPANIES), "source": "naukri"}
    jobs.append(j)
    edges += [{"job_id": j["job_id"], "skill": s} for s in sk]
jobs.sort(key=lambda x: x["job_id"])

json.dump(SKILLS, open(TMP / "processed" / "canonical_skills.json", "w"))
np.save(TMP / "processed" / "skill_embeddings.npy", np.random.RandomState(0).randn(len(SKILLS), 384).astype(np.float32))

pairs = {}
for j in jobs:
    sk = sorted(e["skill"] for e in edges if e["job_id"] == j["job_id"])
    for a in range(len(sk)):
        for b in range(a + 1, len(sk)):
            pairs[(sk[a], sk[b])] = pairs.get((sk[a], sk[b]), 0) + 1


class FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, q, **kw):
        if "MATCH (s:Skill) RETURN s.name" in q:
            return [{"name": s, "score": float(10 + i), "cluster_id": [3, 7, 11][i % 3]} for i, s in enumerate(SKILLS)]
        if "MATCH (j:Job) RETURN" in q:
            return [dict(j) for j in jobs]
        if "MATCH (c:Company) RETURN" in q:
            return [{"name": c, "industry": "Technology", "size_vec": [1, 0, 0, 0],
                     "job_count": sum(1 for j in jobs if j["company"] == c), "cluster_vec": None} for c in COMPANIES]
        if "REQUIRES|PREFERS" in q:
            return [dict(e) for e in edges]
        if "HIRES" in q:
            return [{"company": j["company"], "job_id": j["job_id"]} for j in jobs]
        if "CO_OCCURS" in q:
            return [{"src": a, "dst": b} for (a, b) in pairs]
        if "PREREQUISITE" in q:
            return []
        raise AssertionError(f"예상 못 한 쿼리: {q[:80]}")


class FakeDriver:
    def session(self):
        return FakeSession()


fails = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


# ── Phase 4 ────────────────────────────────────────────────────────────────
from src.phase4.data_builder import build_hetero_data  # noqa: E402
from src.phase4 import trainer as T  # noqa: E402

data, nmap = build_hetero_data(FakeDriver())
check(data["skill"].x.shape[1] == 384 + 1 + 3, f"skill feat dim = 384+1+3 clusters (got {data['skill'].x.shape[1]})")
check(nmap["group_mode"] == "auto" and len(set(nmap["job_groups"])) > 12, f"auto group mode, groups={len(set(nmap['job_groups']))}")
cf = data["company"].x
check(abs(float(cf.mean())) < 1e-3, "company features standardized")

model, best, mp = T.train(data, nmap, epochs=30, predictor_kind="cosine", select_by="last", seed=1, log_every=10)
info = best["train_info"]
check(info["epochs_run"] == 30 and info["best_epoch"] == 30, "select_by=last keeps last epoch")
check(len(info["val_job_ids"]) > 0, "val job ids recorded")
T.save_artifacts(model, best, data, nmap, train_mp_edge_dict=mp)
mdir = TMP / "models"
for f in ["weights.pt", "embeddings.npy", "skill_embeddings_trained.npy", "embeddings_train_only.npy",
          "skill_embeddings_train_only.npy", "node_id_map.pkl", "split_info.json", "training_log.json"]:
    check((mdir / f).exists(), f"artifact {f}")
si = json.load(open(mdir / "split_info.json", encoding="utf-8"))
m = si["final_collapse_metrics"]
check(0 <= m["job_mean_dir_len"] <= 1.0001 and np.isfinite(m["skill_mean_cos"]), f"collapse metrics {m}")

# 재현성 (CPU)
m1, b1, _ = T.train(data, nmap, epochs=5, predictor_kind="cosine", select_by="val_loss", seed=7)
m2, b2, _ = T.train(data, nmap, epochs=5, predictor_kind="cosine", select_by="val_loss", seed=7)
same = all((b1["model"][k] == b2["model"][k]).all() for k in b1["model"])
check(same, "same seed → same weights (train 은 CPU 기본)")

# 다른 설정들 (G1 / G4 재현 경로)
T.train(data, nmap, epochs=5, predictor_kind="mlp", select_by="val_loss", seed=1)
T.train(data, nmap, epochs=5, use_group_split=False, predictor_kind="cosine", select_by="last", seed=1)
check(True, "mlp predictor and legacy random split run")

# 2026-10-07: residual(skip + gate) 구조 — gate 가 0 에서 학습되고, aggr=mean 도 동작
_, rb, _ = T.train(data, nmap, epochs=10, predictor_kind="cosine", select_by="last", seed=1, residual=True, aggr="mean")
g = rb["train_info"]["gate"]
check(g is not None and all(abs(v) > 0 for v in g.values()), f"residual gate learned from 0: {g}")

# 2026-10-07 2단계: 집합 InfoNCE + SBERT 보존 손실이 기록되고 유한
_, nb, _ = T.train(data, nmap, epochs=5, predictor_kind="cosine", select_by="last", seed=1, residual=True,
                   infonce_weight=1.0, sbert_reg_weight=1.0, infonce_batch=64)
last = nb["train_info"]["history"][-1]
_, mb, _ = T.train(data, nmap, epochs=3, predictor_kind="cosine", select_by="last", seed=1, residual=True,
                   infonce_weight=1.0, infonce_batch=64, message_passing=False)
check(mb["train_info"]["message_passing"] is False and np.isfinite(mb["train_info"]["history"][-1]["train_loss"]),
      "no message passing ablation trains")
_, jb, _ = T.train(data, nmap, epochs=3, predictor_kind="cosine", select_by="last", seed=1, residual=True,
                   job_nce_weight=1.0, infonce_batch=64)
check(np.isfinite(jb["train_info"]["history"][-1].get("job_nce", np.nan)), "job-node InfoNCE (B) trains")
check(np.isfinite(last.get("infonce", np.nan)) and np.isfinite(last.get("sbert_reg", np.nan)), f"stage2 losses {last}")

# ── 평가 ──────────────────────────────────────────────────────────────────
import pickle  # noqa: E402

import src.eval.evaluator as ev  # noqa: E402


class Store:
    ready = True

    def __init__(self):
        self.node_id_map = pickle.load(open(mdir / "node_id_map.pkl", "rb"))
        self.job_embeddings = np.load(mdir / "embeddings.npy")
        self.skill_embeddings = np.load(mdir / "skill_embeddings_trained.npy")
        self.job_embeddings_eval = np.load(mdir / "embeddings_train_only.npy")
        self.skill_embeddings_eval = np.load(mdir / "skill_embeddings_train_only.npy")


js = {}
for e in edges:
    js.setdefault(e["job_id"], set()).add(e["skill"])
ev._fetch_all_jobs = lambda session: [
    {"job_id": j["job_id"], "title": j["title"], "category": j["category"], "source": j["source"],
     "skills_set": set(js[j["job_id"]]), "skills_weighted": {s: 1.0 for s in js[j["job_id"]]}} for j in jobs
]


class Norm:
    canonical_skills = SKILLS

    def normalize_skill_list(self, xs):
        return [x for x in xs if x in SKILLS]


st = Store()
for pm, thr, scope in [("legacy", 0.3, "all"), ("dedup", 0.3, "all"), ("dedup", 0.0, "val")]:
    r = ev.leave_one_out_eval(FakeDriver(), st, Norm(), n_samples=40, pool_mode=pm, jaccard_threshold=thr, query_scope=scope)
    check(r and r["n_evaluated"] > 0 and "V4_pure" in r, f"LOO {pm}/{thr}/{scope}: n_eval={r.get('n_evaluated')} "
          f"V2 P@10={r.get('V2_jaccard', {}).get('P@10')} V4 P@10={r.get('V4_graphsage', {}).get('P@10')}")
    check(bool(r) and r.get("store_consistency", {}).get("ok"), "store consistency")

print("\n임시 폴더:", TMP)
print("SMOKE OK" if not fails else f"SMOKE FAIL: {fails}")
sys.exit(1 if fails else 0)
