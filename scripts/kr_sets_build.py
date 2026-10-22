"""
국내 base 세트(data/sets/base) → 정규화 어휘 + Neo4j 적재.
규칙: paper/KR_SETS_EVAL_PREREG_20261022.md 2·3절.

  python scripts/kr_sets_build.py vocab             # data/processed_kr_{W,v3W}/ 생성
  python scripts/kr_sets_build.py load --graph W    # Neo4j wipe 후 base 만 적재 (+Role/NEEDS)
  python scripts/kr_sets_build.py load --graph v3W  # 기존 v3 그래프에 base 증분 적재 (+Role/NEEDS)
  python scripts/kr_sets_build.py skill-map         # 서빙용 canonical_skill_map.pkl (v3W)
  python scripts/kr_sets_build.py vocab --variant K # 조건 K(사전 등록 9절): 한영 병합 + 다국어 SBERT → processed_kr_{W,v3W}_K
  python scripts/kr_sets_build.py load --graph v3W_K

그 다음 Phase 3/4 는 JOBFIT_PROCESSED_DIR=data/processed_kr_<graph> 로 기존 스크립트를 그대로 돌린다.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import pickle
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.common.project_config import PROJECT_ROOT  # noqa: E402
from src.phase1.skill_normalizer import apply_alias, apply_whitelist  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("kr_sets")

SETS_DIR = PROJECT_ROOT / "data" / "sets"
V3_DIR = PROJECT_ROOT / "data" / "processed_merged_v3"
OUT_DIRS = {g: PROJECT_ROOT / "data" / f"processed_kr_{g}" for g in ("W", "v3W", "W_K", "v3W_K", "W_K1", "v3W_K1")}
# 조건 K: 한글 이름 → 정확한 영어 번역어 (사전 등록 9절). 번역어는 아래 v3 정규화 경로를 그대로 탄다.
KO_EN: dict[str, list[str]] = json.load(open(Path(__file__).with_name("skill_ko_en.json"), encoding="utf-8"))
MSBERT = "paraphrase-multilingual-MiniLM-L12-v2"

# CRAWL_EVAL_PREREG_20261019 3절 4번 — 평가 스크립트 안에만 두고 config/skill_aliases.json 은 바꾸지 않는다
EXTRA_ALIASES = {
    "Amazon ECS": "ECS", "Amazon Aurora": "Aurora", "관계형 데이터베이스": "RDBMS",
    "벡터 데이터베이스": "Vector Databases", "자연어 처리": "NLP", "방화벽": "Firewall",
    "Transformer": "Transformers", "강화학습": "Reinforcement Learning", "MSA": "Microservices",
    "C": "C Programming", "TCP/IP": "TCP",
}


def v3_mapper(ko_en: bool = False):
    """국내 스킬 이름 → v3 표준 스킬 (없으면 None). 퍼지 매칭 없음. ko_en: 조건 K 한영 번역어도 시도."""
    canon = json.load(open(V3_DIR / "canonical_skills.json", encoding="utf-8"))
    canon_set = set(canon)
    lower_canon = {c.lower(): c for c in canon}
    skill_map = pickle.load(open(V3_DIR / "canonical_skill_map.pkl", "rb"))
    lower_map: dict[str, str] = {}
    for raw, c in skill_map.items():
        lower_map.setdefault(raw.lower(), c)

    def one(name: str) -> str | None:
        for c in (apply_alias(name), apply_whitelist(name), skill_map.get(name),
                  lower_map.get(name.lower()), lower_canon.get(name.lower())):
            if c and c in canon_set:
                return c
        return None

    def m(name: str) -> str | None:
        name = EXTRA_ALIASES.get(name, name)
        hit = one(name)
        if hit is None and ko_en:
            hit = next((c for c in map(one, KO_EN.get(name, [])) if c), None)
        return hit
    return canon, m


def read_set(name: str) -> dict[str, pd.DataFrame]:
    d = SETS_DIR / name
    return {k: pd.read_csv(d / f"{k}.csv", dtype=str, keep_default_na=False)
            for k in ("jobs", "job_skill", "job_role", "roles", "companies")}


def tech_rows(js: pd.DataFrame) -> pd.DataFrame:
    t = js[js.skill_id.str.startswith("tech:")].copy()
    t["raw"] = t.skill_id.str.slice(5).str.strip()
    return t[t.raw != ""]


def build_vocab(base_tech: pd.DataFrame, ko_en: bool = False):
    """base tech 스킬 → 표준 이름. v3 에 있으면 v3 이름, 없으면 원래 이름(대소문자 통일, 최빈 표기)."""
    v3_canon, m = v3_mapper(ko_en)
    freq = Counter(base_tech.raw)
    new_rep: dict[str, str] = {}          # lower → 대표 표기
    for raw in sorted(freq, key=lambda s: (-freq[s], s)):
        if m(raw) is None:
            new_rep.setdefault(raw.lower(), raw)

    def to_canon(raw: str) -> str | None:
        return m(raw) or new_rep.get(raw.lower())
    return v3_canon, sorted(set(new_rep.values())), to_canon


def job_skill_lists(tech: pd.DataFrame, to_canon) -> dict[str, tuple[list[str], list[str]]]:
    """job_id → (used, preferred) 표준 스킬. used 와 겹치는 preferred 는 뺀다."""
    out: dict[str, tuple[list[str], list[str]]] = {}
    for jid, g in tech.groupby("job_id", sort=False):
        used, pref = [], []
        for raw, rel in zip(g.raw, g.relation):
            c = to_canon(raw)
            if c is None:
                continue
            (used if rel == "used" else pref).append(c)
        used = list(dict.fromkeys(used))
        pref = [s for s in dict.fromkeys(pref) if s not in used]
        out[jid] = (used, pref)
    return out


def base_frame(base: dict[str, pd.DataFrame], skills: dict) -> pd.DataFrame:
    from src.phase1.categorizer import classify_single, load_rules
    rules = load_rules()
    rname = dict(zip(base["roles"].role_id, base["roles"].name))
    roles_of = base["job_role"].groupby("job_id").role_id.apply(list).to_dict()
    cname = dict(zip(base["companies"].company_id, base["companies"].name))
    rows = []
    for j in base["jobs"].itertuples():
        used, pref = skills.get(j.job_id, ([], []))
        role = "/".join(rname[r] for r in roles_of.get(j.job_id, []))
        rows.append({
            "job_id": f"wanted:{j.job_id}", "job_title": j.title,
            "company": cname.get(j.company_id, ""), "role": role,
            "category": classify_single(j.title, role, rules, ",".join(used + pref)),
            "source": "wanted", "country": "Korea", "location": j.location,
            "experience": f"{j.career_min}-{j.career_max}".strip("-"),
            "job_posting_date": j.posted_at, "job_description": "",
            "canonical_skills": used, "canonical_preferred_skills": pref,
        })
    return pd.DataFrame(rows)


def role_needs(base: dict[str, pd.DataFrame], skills: dict) -> list[dict]:
    """role_skill.csv 와 같은 규칙(base 공고만, 2건 이상)을 표준 스킬 이름으로 다시 센다."""
    roles_of = base["job_role"].groupby("job_id").role_id.apply(list).to_dict()
    n_role = Counter(r for rs in roles_of.values() for r in rs)
    cnt: Counter = Counter()
    for jid, rs in roles_of.items():
        used, pref = skills.get(jid, ([], []))
        for r in rs:
            for s in used:
                cnt[(r, s, "used")] += 1
            for s in pref:
                cnt[(r, s, "preferred")] += 1
    return [{"role": r, "skill": s, "rel": rel, "jobs": c, "share": round(c / n_role[r], 4)}
            for (r, s, rel), c in cnt.items() if c >= 2]


def cmd_vocab(variant: str = "") -> None:
    from sentence_transformers import SentenceTransformer
    k = variant == "K"   # K1: 한영 병합만, 임베딩은 1차 방식
    sfx = f"_{variant}" if variant else ""
    base = read_set("base")
    base_tech = tech_rows(base["job_skill"])
    v3_canon, new_names, to_canon = build_vocab(base_tech, ko_en=bool(variant))
    skills = job_skill_lists(base_tech, to_canon)
    df = base_frame(base, skills)

    v3_idx = {s: i for i, s in enumerate(v3_canon)}
    if k:   # K2: v3 스킬까지 전부 다국어 SBERT 로 다시 인코딩
        enc = SentenceTransformer(MSBERT).encode(
            v3_canon + new_names, batch_size=256, show_progress_bar=False, normalize_embeddings=True)
        new_emb = dict(zip(v3_canon + new_names, enc))
    else:
        v3_emb = np.load(V3_DIR / "skill_embeddings.npy")
        enc = SentenceTransformer("all-MiniLM-L6-v2").encode(
            new_names, batch_size=256, show_progress_bar=False, normalize_embeddings=True)
        new_emb = dict(zip(new_names, enc))

    used_in_base = sorted({s for u, p in skills.values() for s in u + p})
    vocabs = {"W" + sfx: used_in_base, "v3W" + sfx: v3_canon + new_names}   # v3W: v3 행 순서 유지 + 새 스킬 뒤에
    for g, vocab in vocabs.items():
        out = OUT_DIRS[g]
        out.mkdir(parents=True, exist_ok=True)
        emb = np.stack([new_emb[s] if k or s not in v3_idx else v3_emb[v3_idx[s]] for s in vocab]).astype(np.float32)
        json.dump(vocab, open(out / "canonical_skills.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        np.save(out / "skill_embeddings.npy", emb)
        df.to_pickle(out / "kr_base_jobs.pkl")
        json.dump(role_needs(base, skills), open(out / "role_needs.json", "w", encoding="utf-8"), ensure_ascii=False)
        logger.info(f"[{g}] vocab {len(vocab)} (v3 {sum(s in v3_idx for s in vocab)}, 새 {sum(s not in v3_idx for s in vocab)}) → {out}")

    n_raw = base_tech.raw.nunique()
    n_hit = sum(1 for r in base_tech.raw.unique() if to_canon(r) in v3_idx)
    stats = {
        "base_jobs": len(df), "base_tech_raw_unique": n_raw, "base_tech_raw_to_v3_unique": n_hit,
        "base_tech_occ_to_v3": round(float(np.mean([to_canon(r) in v3_idx for r in base_tech.raw])), 4),
        "new_skills": len(new_names), "jobs_without_used": int(sum(1 for u, _ in skills.values() if not u)),
        "category_dist": df.category.value_counts().to_dict(),
    }
    json.dump(stats, open(OUT_DIRS["v3W" + sfx] / "kr_build_stats.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    logger.info(json.dumps(stats, ensure_ascii=False))


def cmd_skill_map(variant: str = "") -> None:
    """서빙용 정규화 사전(canonical_skill_map.pkl): v3 사전 + 국내 원래 표기 → 표준 이름 + 추가 별칭.
    vocab 와 분리 — vocab 을 다시 돌리면 학습에 쓴 skill_embeddings.npy 가 바뀔 수 있어서."""
    base_tech = tech_rows(read_set("base")["job_skill"])
    _, new_names, to_canon = build_vocab(base_tech, ko_en=bool(variant))
    skill_map = dict(pickle.load(open(V3_DIR / "canonical_skill_map.pkl", "rb")))
    skill_map.update({s: s for s in new_names})
    skill_map.update({raw: to_canon(raw) for raw in base_tech.raw.unique()})
    skill_map.update(EXTRA_ALIASES)
    out = OUT_DIRS["v3W" + (f"_{variant}" if variant else "")]
    vocab = set(json.load(open(out / "canonical_skills.json", encoding="utf-8")))
    bad = {k: v for k, v in skill_map.items() if v not in vocab}
    for k in bad:   # v3 사전에도 어휘 밖 대상이 있으면 빼고 보고 (서빙에서 None 처리와 같음)
        del skill_map[k]
    pickle.dump(skill_map, open(out / "canonical_skill_map.pkl", "wb"))
    logger.info(f"canonical_skill_map.pkl: {len(skill_map)}개 (어휘 밖 대상 {len(bad)}개 제외) → {out}")


def get_driver():
    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(PROJECT_ROOT / ".env")
    return GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"),
                                auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "")))


def cmd_load(graph: str) -> None:
    from src.phase2.graph_loader import load_all
    from src.phase2.schema import init_schema
    out = OUT_DIRS[graph]
    vocab = json.load(open(out / "canonical_skills.json", encoding="utf-8"))
    emb = np.load(out / "skill_embeddings.npy")
    df = pd.read_pickle(out / "kr_base_jobs.pkl")
    needs = json.load(open(out / "role_needs.json", encoding="utf-8"))
    base = read_set("base")

    driver = get_driver()
    driver.verify_connectivity()
    init_schema(driver)
    with driver.session() as s:
        s.run("CREATE CONSTRAINT role_id IF NOT EXISTS FOR (r:Role) REQUIRE r.role_id IS UNIQUE")
        s.run("MATCH (r:Role) DETACH DELETE r")
        if graph.startswith("v3W"):
            n_v3 = s.run("MATCH (j:Job) WHERE j.source <> 'wanted' RETURN count(j) AS c").single()["c"]
            if n_v3 == 0:
                raise RuntimeError("v3W: Neo4j 에 v3 공고가 없음 — v3 볼륨 백업을 먼저 복원")
            s.run("MATCH (j:Job {source:'wanted'}) DETACH DELETE j")   # 재실행 안전
    # W: wipe 후 전체 / v3W: v3 위에 증분 (CO_OCCURS count 누적, Skill importance·cluster 는 Phase 3 에서 다시 계산)
    load_all(driver, df, vocab, emb, mode="full" if graph.startswith("W") else "incremental")

    with driver.session() as s:
        s.run("UNWIND $rows AS r MERGE (ro:Role {role_id: r.id}) SET ro.name = r.name",
              rows=[{"id": i, "name": n} for i, n in zip(base["roles"].role_id, base["roles"].name)])
        s.run("UNWIND $rows AS r MATCH (j:Job {job_id: r.job}) MATCH (ro:Role {role_id: r.role}) MERGE (j)-[:HAS_ROLE]->(ro)",
              rows=[{"job": f"wanted:{j}", "role": r} for j, r in zip(base["job_role"].job_id, base["job_role"].role_id)])
        s.run("UNWIND $rows AS r MATCH (ro:Role {role_id: r.role}) MATCH (sk:Skill {name: r.skill}) "
              "MERGE (ro)-[e:NEEDS {relation: r.rel}]->(sk) SET e.jobs = r.jobs, e.share = r.share", rows=needs)
        counts = {k: s.run(q).single()["c"] for k, q in {
            "Job": "MATCH (n:Job) RETURN count(n) AS c",
            "Job(wanted)": "MATCH (n:Job {source:'wanted'}) RETURN count(n) AS c",
            "Skill": "MATCH (n:Skill) RETURN count(n) AS c",
            "Company": "MATCH (n:Company) RETURN count(n) AS c",
            "Role": "MATCH (n:Role) RETURN count(n) AS c",
            "REQUIRES": "MATCH ()-[r:REQUIRES]->() RETURN count(r) AS c",
            "PREFERS": "MATCH ()-[r:PREFERS]->() RETURN count(r) AS c",
            "HIRES": "MATCH ()-[r:HIRES]->() RETURN count(r) AS c",
            "CO_OCCURS": "MATCH ()-[r:CO_OCCURS]->() RETURN count(r) AS c",
            "PREREQUISITE": "MATCH ()-[r:PREREQUISITE]->() RETURN count(r) AS c",
            "HAS_ROLE": "MATCH ()-[r:HAS_ROLE]->() RETURN count(r) AS c",
            "NEEDS": "MATCH ()-[r:NEEDS]->() RETURN count(r) AS c",
        }.items()}
    driver.close()
    json.dump(counts, open(out / "neo4j_counts.json", "w"), indent=2)
    logger.info(f"[{graph}] Neo4j: {counts}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["vocab", "load", "skill-map"])
    p.add_argument("--graph", choices=list(OUT_DIRS))
    p.add_argument("--variant", choices=["", "K", "K1"], default="")
    a = p.parse_args()
    {"vocab": lambda: cmd_vocab(a.variant), "skill-map": lambda: cmd_skill_map(a.variant)}.get(
        a.cmd, lambda: cmd_load(a.graph))()
