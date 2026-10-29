"""사람 판정 vs 자동 오답 판정(Wrong@10) 일치도. 집계 수치만 출력한다(공고 제목 없음).
저장소 루트에서: python scripts/validation_agreement.py 시트1.csv [시트2.csv ...]
  - 판정자마다: 자동↔사람 혼동표, 일치율, Cohen's κ, 자동 오답/정답 중 사람 동의 비율(Wilson 95% CI)
  - 판정자 2명 이상: 판정자 쌍별 κ, 다수결(동률은 제외) vs 자동"""
import csv, itertools, math, sys

KEY = "data/validation/wrong_label_key.csv"


def labels(path):
    rows = list(csv.reader(open(path, encoding="utf-8-sig")))[1:]
    return {r[0]: int(r[-2]) for r in rows if r[-2].strip() in ("0", "1")}


def kappa(a, b):
    ids = [i for i in a if i in b]
    n = len(ids); po = sum(a[i] == b[i] for i in ids) / n
    pa, pb = sum(a[i] for i in ids) / n, sum(b[i] for i in ids) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return po, (po - pe) / (1 - pe), n


def wilson(k, n, z=1.96):
    p = k / n; c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{k}/{n} = {p:.3f} (95% CI {c - h:.3f}–{c + h:.3f})"


def vs_auto(name, h, auto):
    n = {(x, y): sum(1 for i in h if auto[i] == x and h[i] == y) for x in (0, 1) for y in (0, 1)}
    po, k, N = kappa(auto, h)
    print(f"\n## {name}  (판정 {N}건)")
    print("| 자동 \\ 사람 | 틀림(1) | 관련(0) |\n|---|---|---|")
    print(f"| 자동 오답(1) | {n[1, 1]} | {n[1, 0]} |\n| 자동 정답(0) | {n[0, 1]} | {n[0, 0]} |")
    print(f"- 일치율 {po:.3f}, Cohen's κ {k:.3f}")
    print(f"- 자동 오답 중 사람도 틀림: {wilson(n[1, 1], n[1, 1] + n[1, 0])}")
    print(f"- 자동 정답 중 사람도 관련: {wilson(n[0, 0], n[0, 0] + n[0, 1])}")


if __name__ == "__main__":
    auto = {r["id"]: int(r["auto_wrong"]) for r in csv.DictReader(open(KEY, encoding="utf-8"))}
    H = {p: labels(p) for p in sys.argv[1:]}
    for p, h in H.items():
        vs_auto(p, h, auto)
    if len(H) > 1:
        print("\n## 판정자 간")
        for (p, a), (q, b) in itertools.combinations(H.items(), 2):
            po, k, n = kappa(a, b)
            print(f"- {p} vs {q}: 일치율 {po:.3f}, κ {k:.3f} ({n}건)")
        votes = {i: [h[i] for h in H.values() if i in h] for i in auto}
        maj = {i: int(sum(v) * 2 > len(v)) for i, v in votes.items() if v and sum(v) * 2 != len(v)}
        vs_auto(f"다수결 (동률 {sum(1 for v in votes.values() if v and sum(v) * 2 == len(v))}건 제외)", maj, auto)
