"""
(실험) 직군별 '추정 우대 스킬' PREFERS 엣지 적용/제거 — 원본 데이터에 우대 스킬 컬럼이 없어 V3 ≡ V2 (C8) 인 상태를 보완.

  python scripts/derive_preferred_skills.py             # 미리보기 (DB 변경 없음): 직군별 선정 스킬 · 추가될 엣지 수
  python scripts/derive_preferred_skills.py --apply     # 기존 derived 엣지 삭제 후 다시 생성 (멱등)
  python scripts/derive_preferred_skills.py --remove    # source:'derived' 엣지만 삭제 → 원래 상태

규칙은 config/derived_preferred.json. 엣지: (Job)-[:PREFERS {weight: 0.5, source: 'derived'}]->(Skill)
원본 PREFERS(source 속성 없음)는 건드리지 않는다. Phase 1 산출물 · 모델은 변경하지 않는다 (Neo4j 에만 추가).

[정직성 / 한계 — R0]
  - 실제 공고가 우대한다고 쓴 스킬이 아니라 '같은 직군에서 자주 쓰이는 언어·툴' 이라는 추정치다. 보고 시 반드시 'derived' 로 표기.
  - 직군 통계를 전체 공고(검증 공고 포함)로 계산 → 약한 누수 (A3 와 같은 종류).
  - PREFERS 는 Phase 2' (company_features) / Phase 3 / Phase 4 (positive 엣지) 와 API(jobs/explain/company/roadmap)도 읽는다.
    적용한 채로 그 단계를 다시 돌리거나 서버를 띄우면 그쪽에도 반영된다. 재학습 전에는 --remove 할 것.
  - 평가: run_eval 기본값은 PREFERS 스킬도 정답 판정(skills_set)에 넣는다 → 모든 방법의 정답이 바뀜.
    V3 효과만 보려면 JOBFIT_EVAL_SKILLSET=requires 로 평가 (정답·V1/V2/V4 는 REQUIRES 만, V3 가중치에만 PREFERS 사용).
"""
import argparse
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402
from neo4j import GraphDatabase  # noqa: E402

load_dotenv(ROOT / ".env")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("derive_preferred")

CONFIG = ROOT / "config" / "derived_preferred.json"


def select_preferred(job_skills: dict[str, set], job_cat: dict[str, str], cfg: dict) -> dict[str, list[str]]:
    """직군별 추정 우대 스킬 (allowlist ∩ 비율 >= min_share ∩ lift >= min_lift, 비율 순 top_k)."""
    allow = set(cfg["allowlist"])
    n_all = len(job_skills)
    glob = Counter(s for ss in job_skills.values() for s in ss)
    by_cat: dict[str, list[str]] = defaultdict(list)
    for jid, c in job_cat.items():
        by_cat[c].append(jid)
    out = {}
    for cat, jids in sorted(by_cat.items()):
        cnt = Counter(s for j in jids for s in job_skills[j])
        cands = []
        for s, k in cnt.items():
            share = k / len(jids)
            if s in allow and share >= cfg["min_share"] and share / (glob[s] / n_all) >= cfg["min_lift"]:
                cands.append((-share, s))
        out[cat] = [s for _, s in sorted(cands)[: cfg["top_k"]]]
    return out


def remove(session) -> int:
    n = session.run("MATCH ()-[r:PREFERS {source:'derived'}]->() RETURN count(r) AS c").single()["c"]
    session.run("MATCH ()-[r:PREFERS {source:'derived'}]->() CALL { WITH r DELETE r } IN TRANSACTIONS OF 50000 ROWS").consume()
    return n


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true")
    g.add_argument("--remove", action="store_true")
    ap.add_argument("--config", default=str(CONFIG))
    args = ap.parse_args()
    cfg = json.load(open(args.config, encoding="utf-8"))

    drv = GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"),
                               auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "")))
    with drv.session() as s:
        if args.remove:
            logger.info(f"derived PREFERS {remove(s)}개 삭제")
            return
        job_skills: dict[str, set] = defaultdict(set)
        job_cat: dict[str, str] = {}
        for r in s.run("MATCH (j:Job)-[:REQUIRES]->(k:Skill) RETURN j.job_id AS jid, j.category AS cat, k.name AS skill"):
            job_skills[r["jid"]].add(r["skill"])
            job_cat[r["jid"]] = r["cat"]
        pref = select_preferred(job_skills, job_cat, cfg)
        rows = [{"jid": j, "skill": sk} for j, c in job_cat.items() for sk in pref.get(c, []) if sk not in job_skills[j]]
        per_cat = Counter(job_cat[r["jid"]] for r in rows)
        for c, sks in pref.items():
            logger.info(f"  [{c}] 추정 우대 스킬 {sks} → 엣지 {per_cat.get(c, 0)}개")
        logger.info(f"총 {len(rows)}개 엣지 (공고 {len(job_cat)}건)")
        summary = {"config": cfg, "preferred_by_category": pref, "edges": len(rows), "edges_by_category": dict(per_cat)}
        (ROOT / "logs").mkdir(exist_ok=True)
        json.dump(summary, open(ROOT / "logs" / "derived_preferred_summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        if not args.apply:
            logger.info("미리보기만 (DB 변경 없음). 적용: --apply")
            return
        logger.info(f"기존 derived PREFERS {remove(s)}개 삭제 후 재생성")
        for i in range(0, len(rows), 20000):
            s.run(
                "UNWIND $rows AS r MATCH (j:Job {job_id: r.jid}) MATCH (k:Skill {name: r.skill}) "
                "CREATE (j)-[:PREFERS {weight: $w, source: 'derived'}]->(k)",
                rows=rows[i:i + 20000], w=cfg["weight"],
            ).consume()
        n = s.run("MATCH ()-[r:PREFERS {source:'derived'}]->() RETURN count(r) AS c").single()["c"]
        logger.info(f"적용 완료: derived PREFERS {n}개")


if __name__ == "__main__":
    main()
