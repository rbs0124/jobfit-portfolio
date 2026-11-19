"""
선수 관계 사람 판정 채점 — docs/ROADMAP_PLAN_20261119.md 2.4절.

  python scripts/score_prereq_judgment.py

results/prereq_judgment_20261119.csv 의 '판정' 열(맞음/틀림/모름)을 채운 뒤 실행.
판정자는 출처를 모른다 (출처는 _key.csv: old = 이전 동시출현 무작위 100개, new = config/roadmap_prereq.csv, both = 둘 다).
정확도 = 맞음 / (맞음 + 틀림), '모름'은 따로 센다. 95% 구간은 Wilson.
"""
import csv
import math
from collections import Counter
from pathlib import Path

R = Path(__file__).resolve().parents[1] / "results"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return (0.0, 0.0)
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(c - h, 3), round(c + h, 3))


def main() -> None:
    key = {r["id"]: r["source"] for r in csv.DictReader(open(R / "prereq_judgment_20261119_key.csv", encoding="utf-8-sig"))}
    rows = list(csv.DictReader(open(R / "prereq_judgment_20261119.csv", encoding="utf-8-sig")))
    col = next(c for c in rows[0] if c.startswith("판정"))
    for group, srcs in (("이전(동시출현)", {"old", "both"}), ("새(관계 목록)", {"new", "both"})):
        c = Counter(r[col].strip() for r in rows if key[r["id"]] in srcs)
        ok, bad = c["맞음"], c["틀림"]
        n = ok + bad
        acc = f"{ok / n:.3f} {wilson(ok, n)}" if n else "-"
        print(f"{group}: 맞음 {ok} / 틀림 {bad} / 모름 {c['모름']} / 미판정 {c['']} → 정확도 {acc}")


if __name__ == "__main__":
    assert wilson(0, 0) == (0.0, 0.0) and wilson(10, 10)[1] == 1.0
    main()
