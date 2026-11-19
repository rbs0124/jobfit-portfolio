"""
국내(원티드) 공고 직군(category) 재분류 — 서비스 직군 필터용 (2026-11-19).

  python scripts/kr_recategorize.py           # 바뀌는 공고만 results/kr_recategorize_20261119.csv 로 (Neo4j 안 바꿈)
  python scripts/kr_recategorize.py --apply   # 위 결과를 Neo4j j.category 에 반영
  python scripts/kr_recategorize.py --revert  # CSV 의 old 값으로 되돌림

문제: 원티드 직무 라벨은 공고 하나에 여럿 붙고 느슨하다 ('백엔드 개발자' 공고에 '웹 개발자', 게임 아티스트 공고에 '모바일 게임 개발자').
기존 src/phase1/categorizer.classify_single 은 직무 라벨을 제목보다 먼저 봐서 제목과 다른 직군이 붙었다.
여기서는 제목을 먼저 보고, 그다음 국내 보안 단어, 개발 직군이 아닌 제목, 마지막에 직무 라벨 순서로 판단한다.

영향 범위: Neo4j 국내 공고의 category 속성만 (서비스 직군 필터·기업 분석·로드맵 직군 기술).
평가(scripts/eval_kr_sets.py)는 직군이 아니라 직무 라벨(job_role)로 채점하므로 수치는 바뀌지 않는다.
이미 학습된 모델도 그대로다. 공통 분류기(해외 v3 Phase 1)와 config/category_rules.json 은 바꾸지 않는다.
[주의] scripts/kr_sets_build.py 로 그래프를 다시 적재하면 예전 분류로 돌아가므로 이 스크립트를 --apply 로 다시 실행해야 한다.
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kr_sets_build import get_driver  # noqa: E402
from src.common.project_config import PROJECT_ROOT  # noqa: E402
from src.phase1.categorizer import _kw_pattern, _match_keywords, _normalize, _skill_hint_category, load_rules  # noqa: E402

OUT = PROJECT_ROOT / "results" / "kr_recategorize_20261119.csv"
# 국내 제목에서 보안 업무를 나타내는 단어 (표준 규칙의 '보안 엔지니어'·'정보보안' 등보다 넓게). 단어 경계 매칭이라 'ESTsecurity' 는 안 걸림
KR_SECURITY_TITLE = ["보안", "security", "해킹", "모의해킹", "화이트해킹", "취약점", "침투", "red team", "레드팀", "정보보호", "개인정보"]
# 개발 직군이 아닌 제목 → Unknown (직무 라벨 '모바일 게임 개발자' 등으로 개발 직군에 들어가던 것)
NON_DEV_TITLE = ["아티스트", "artist", "레벨 디자이너", "게임 기획", "원화가", "사운드 디자이너"]


# 표준 제목 키워드에 없어 DevOps 'platform engineer'·'시스템 엔지니어'로 가던 것 (직무명 자체일 때만 — 좁게)
KR_EXTRA_TITLE = {"Data": ["data platform engineer", "데이터 플랫폼 엔지니어"], "ML/AI": ["추천 시스템"]}


def _first_title_category(title: str, rules: dict) -> tuple[str | None, bool]:
    """제목에 걸린 직군 키워드 중 제목에서 가장 앞에 나온 것 (보통 직무명). 범용 키워드('Software Engineer')는
    구체 키워드가 하나도 없을 때만 쓴다. 반환: (직군, 범용 제목 여부)."""
    text = _normalize(title)
    generic = {g.lower() for g in rules.get("generic_title_keywords", [])}
    hits = []   # (시작 위치, 직군 순서, 직군, 범용 여부)
    for order, (cat, kw) in enumerate(rules["rules"].items()):
        for k in kw["title_keywords"] + KR_EXTRA_TITLE.get(cat, []):
            m = k.strip() and _kw_pattern(k).search(text)
            if m:
                hits.append((m.start(), order, cat, k.strip().lower() in generic))
    specific = [h for h in hits if not h[3]]
    if specific:
        return min(specific)[2], False
    return (min(hits)[2], True) if hits else (None, False)


def classify_kr(title: str, role: str, rules: dict, skills_text: str = "") -> str:
    cat_rules = rules["rules"]
    sec_role = lambda r: _match_keywords(r, cat_rules["Security"]["role_keywords"])  # noqa: E731
    roles = [r for r in role.split("|") if r.strip()]   # 직무 이름에 '/' 가 있어('DevOps / 시스템 관리자') '|' 로 잇는다
    # 0. 보안 공고 지키기: 제목 보안 단어 + 직무 라벨 보안, 또는 직무 라벨이 보안뿐
    if (_match_keywords(title, KR_SECURITY_TITLE) and sec_role(role)) or (roles and all(map(sec_role, roles))):
        return "Security"
    # 1. 제목 직군 키워드 (가장 앞에 나온 것). 범용 제목('Software Engineer')만 있으면 직무 라벨에 양보
    cat, is_generic = _first_title_category(title, rules)
    if cat and not is_generic:
        return cat
    fallback = (_skill_hint_category(skills_text, rules) or cat) if cat else None
    if _match_keywords(title, KR_SECURITY_TITLE):  # 3. 국내 보안 단어
        return "Security"
    if _match_keywords(title, NON_DEV_TITLE):      # 4. 개발 직군 아님
        return "Unknown"
    for cat, kw in cat_rules.items():            # 5. 직무 라벨 (classify_single 1단계)
        if _match_keywords(role, kw["role_keywords"]):
            return cat
    return fallback or "Unknown"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--revert", action="store_true")
    a = ap.parse_args()
    d = get_driver()
    with d.session() as s:
        if a.revert:
            rows = list(csv.DictReader(open(OUT, encoding="utf-8-sig")))
            s.run("UNWIND $rows AS r MATCH (j:Job {job_id: r.job_id}) SET j.category = r.old",
                  rows=[{"job_id": r["job_id"], "old": r["old"]} for r in rows])
            print(f"되돌림 {len(rows)}건")
            return
        jobs = s.run("""
            MATCH (j:Job {source: 'wanted'})
            OPTIONAL MATCH (j)-[:HAS_ROLE]->(r:Role)
            OPTIONAL MATCH (j)-[:REQUIRES|PREFERS]->(k:Skill)
            RETURN j.job_id AS job_id, j.title AS title, j.category AS old,
                   collect(DISTINCT r.name) AS roles, collect(DISTINCT k.name) AS skills
            ORDER BY job_id""").data()
        rules = load_rules()
        changes = []
        for j in jobs:
            new = classify_kr(j["title"] or "", " | ".join(sorted(j["roles"])), rules, ",".join(j["skills"]))
            if new != j["old"]:
                changes.append({"job_id": j["job_id"], "title": j["title"], "roles": " | ".join(sorted(j["roles"])),
                                "old": j["old"], "new": new})
        if not changes:   # 반영 뒤 다시 돌리면 0건 — 되돌리기용 CSV(old 값)를 덮어쓰지 않는다
            print(f"국내 공고 {len(jobs)}건 중 변경 0건 (이미 반영됨, {OUT.name} 유지)")
            return
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["job_id", "title", "roles", "old", "new"])
            w.writeheader()
            w.writerows(changes)
        before = Counter(j["old"] for j in jobs)
        after = before.copy()
        for c in changes:
            after[c["old"]] -= 1
            after[c["new"]] += 1
        print(f"국내 공고 {len(jobs)}건 중 {len(changes)}건 변경 → {OUT}")
        print("이동:", Counter((c["old"], c["new"]) for c in changes).most_common())
        print("분포 전:", dict(before.most_common()))
        print("분포 후:", dict(after.most_common()))
        if a.apply:
            s.run("UNWIND $rows AS r MATCH (j:Job {job_id: r.job_id}) SET j.category = r.new", rows=changes)
            print("Neo4j 반영 완료")
    d.close()


if __name__ == "__main__":
    main()
