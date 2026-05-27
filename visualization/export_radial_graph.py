"""
방사형 트리 → Gephi / Cytoscape / yEd 등 데스크톱 도구용보내기.

브라우저 HTML은 노드 100만+ 에서 멈춤. 전체 데이터는 GEXF·CSV로 열기.

실행:
  python visualization/export_radial_graph.py
  python visualization/export_radial_graph.py --from-tree visualization/output/radial_graph_tree.json
  python visualization/export_radial_graph.py --shard-companies   # 회사별 gexf (용량 분할)
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
import xml.sax.saxutils as xml_escape
from pathlib import Path

VIS_DIR = Path(__file__).resolve().parent
if str(VIS_DIR) not in sys.path:
    sys.path.insert(0, str(VIS_DIR))

OUTPUT_DIR = VIS_DIR / "output"
ROOT_NODE_ID = "root:jobfit"


def safe_id(prefix: str, key: str) -> str:
    s = re.sub(r"[^\w\-.]", "_", key, flags=re.UNICODE)
    return f"{prefix}:{s}"[:200]


def walk_tree(tree: dict):
    """(node_id, label, node_type, level, color, parent_id) yield."""
    root = tree.get("name", "JobFit")
    yield ROOT_NODE_ID, root, "root", 0, tree.get("color", "#38bdf8"), None
    for company in tree.get("children", []):
        cname = company.get("name", "")
        cid = safe_id("company", cname)
        yield cid, cname, "company", 1, company.get("color", ""), ROOT_NODE_ID
        for job in company.get("children", []):
            jid = job.get("job_id") or job.get("name", "")
            jnid = safe_id("job", f"{cname}|{jid}")
            yield (
                jnid,
                job.get("name", jid),
                "job",
                2,
                job.get("color", ""),
                cid,
            )
            for skill in job.get("children", []):
                sname = skill.get("name", "")
                snid = safe_id("skill", f"{jnid}|{sname}")
                yield (
                    snid,
                    sname,
                    "skill",
                    3,
                    skill.get("color", ""),
                    jnid,
                )


def count_walk(tree: dict) -> dict:
    n = {"root": 0, "company": 0, "job": 0, "skill": 0, "edges": 0}
    for _nid, _l, t, _lv, _c, parent in walk_tree(tree):
        n[t] = n.get(t, 0) + 1
        if parent:
            n["edges"] += 1
    return n


def export_csv(
    tree: dict,
    nodes_path: Path,
    edges_path: Path,
    gzip_out: bool,
) -> None:
    nodes_path.parent.mkdir(parents=True, exist_ok=True)

    def open_out(p: Path, fieldnames: list[str]):
        if gzip_out:
            f = gzip.open(str(p) + ".gz", "wt", encoding="utf-8", newline="")
            path = Path(str(p) + ".gz")
        else:
            f = open(p, "w", encoding="utf-8", newline="")
            path = p
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        return f, w, path

    nf, nw, nodes_final = open_out(
        nodes_path,
        ["Id", "Label", "Type", "Level", "Color"],
    )
    ef, ew, edges_final = open_out(
        edges_path,
        ["Source", "Target", "Type", "Directed"],
    )
    try:
        for nid, label, ntype, level, color, parent in walk_tree(tree):
            nw.writerow(
                {
                    "Id": nid,
                    "Label": label,
                    "Type": ntype,
                    "Level": level,
                    "Color": color,
                }
            )
            if parent:
                ew.writerow(
                    {
                        "Source": parent,
                        "Target": nid,
                        "Type": "TREE",
                        "Directed": "true",
                    }
                )
    finally:
        nf.close()
        ef.close()
    print(f"  {nodes_final}")
    print(f"  {edges_final}")


def export_gexf(tree: dict, path: Path, gzip_out: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    final = Path(f"{path}.gz") if gzip_out else path
    out = gzip.open(final, "wt", encoding="utf-8") if gzip_out else open(
        final, "w", encoding="utf-8"
    )

    def esc(s: str) -> str:
        return xml_escape.escape(str(s))

    out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
    out.write(
        '<gexf xmlns="http://www.gexf.net/1.2draft" version="1.2">\n'
        '<graph mode="static" defaultedgetype="directed">\n'
        '<attributes class="node">\n'
        '<attribute id="0" title="Type" type="string"/>\n'
        '<attribute id="1" title="Level" type="integer"/>\n'
        '</attributes>\n'
        "<nodes>\n"
    )
    edges_buf: list[tuple[str, str]] = []
    for nid, label, ntype, level, color, parent in walk_tree(tree):
        out.write(
            f'<node id="{esc(nid)}" label="{esc(label)}">'
            f"<attvalues>"
            f'<attvalue for="0" value="{esc(ntype)}"/>'
            f'<attvalue for="1" value="{level}"/>'
            f"</attvalues></node>\n"
        )
        if parent:
            edges_buf.append((parent, nid))
    out.write("</nodes>\n<edges>\n")
    for i, (src, tgt) in enumerate(edges_buf):
        out.write(f'<edge id="{i}" source="{esc(src)}" target="{esc(tgt)}"/>\n')
    out.write("</edges>\n</graph>\n</gexf>\n")
    out.close()
    print(f"  {final}")


def export_company_shards(tree: dict, shard_dir: Path) -> None:
    """회사 하나당 GEXF — Gephi에서 한 회사 전체 직무·스택만 열 때."""
    shard_dir.mkdir(parents=True, exist_ok=True)
    root_name = tree.get("name", "JobFit")
    for company in tree.get("children", []):
        cname = company.get("name", "unknown")
        sub = {
            "name": root_name,
            "type": "root",
            "color": tree.get("color", "#38bdf8"),
            "children": [company],
        }
        fname = safe_id("co", cname).replace(":", "_") + ".gexf"
        export_gexf(sub, shard_dir / fname, gzip_out=False)
    print(f"  회사별 GEXF {len(tree.get('children', []))}개 → {shard_dir}")


def load_tree(path: Path) -> dict:
    print(f"트리 로드: {path}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="방사형 트리 → Gephi/Cytoscape용 GEXF·CSV"
    )
    parser.add_argument(
        "--from-tree",
        type=Path,
        default=OUTPUT_DIR / "radial_graph_tree.json",
        help="기존 radial_graph_tree.json 경로",
    )
    parser.add_argument("--stem", default="radial_graph")
    parser.add_argument(
        "--no-gzip",
        action="store_true",
        help="CSV/GEXF 압축 안 함 (Gephi가 .gz를 못 열 때)",
    )
    parser.add_argument(
        "--shard-companies",
        action="store_true",
        help="회사별 GEXF 추가 생성 (용량·메모리 분할)",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="JSON 없으면 Neo4j에서 트리 재생성 후보내기",
    )
    args = parser.parse_args()

    tree_path = args.from_tree
    if tree_path.exists():
        tree = load_tree(tree_path)
    elif args.rebuild:
        from data_source import fetch_rows_radial_all
        from generate_radial_graph import build_tree_company_job_skill

        rows = fetch_rows_radial_all()
        tree = build_tree_company_job_skill(rows)
        with open(tree_path, "w", encoding="utf-8") as f:
            json.dump(tree, f, ensure_ascii=False)
    else:
        raise SystemExit(
            f"트리 파일 없음: {tree_path}\n"
            "먼저 python visualization/generate_radial_graph.py 실행 또는 --rebuild"
        )

    stats = count_walk(tree)
    print(
        f"노드: 회사 {stats['company']} · 직무 {stats['job']} · 스택 {stats['skill']} "
        f"(엣지 {stats['edges']})"
    )

    stem = args.stem
    out = OUTPUT_DIR
    gzip_out = not args.no_gzip

    print("CSV보내기...")
    export_csv(tree, out / f"{stem}_nodes.csv", out / f"{stem}_edges.csv", gzip_out)

    print("GEXF보내기 (전체, 시간이 걸릴 수 있음)...")
    gexf_path = out / f"{stem}.gexf"
    export_gexf(tree, gexf_path, gzip_out=gzip_out)

    if args.shard_companies:
        print("회사별 GEXF...")
        export_company_shards(tree, out / f"{stem}_by_company")

    guide = out / "RADIAL_VIEW_GEPHI.md"
    guide.write_text(GEPHI_GUIDE, encoding="utf-8")
    print(f"  {guide}")
    print("완료 — Gephi에서 CSV 또는 GEXF를 여세요 (아래 RADIAL_VIEW_GEPHI.md 참고).")


GEPHI_GUIDE = """# JobFit 방사형 전체 데이터 — Gephi에서 보기

HTML 브라우저는 노드 **100만 개 이상**에서 멈춥니다.  
아래 파일은 **전체** JobFit → 회사 → 직무 → 스택 트리입니다.

## 파일

| 파일 | 용도 |
|------|------|
| `radial_graph_nodes.csv` (+ `.gz`) | 노드 목록 |
| `radial_graph_edges.csv` (+ `.gz`) | 부모→자식 엣지 |
| `radial_graph.gexf` (+ `.gz`) | Gephi 한 번에 열기 |
| `radial_graph_by_company/*.gexf` | `--shard-companies` 시 회사별 분할 |

`.gz`는 Gephi가 직접 못 열 수 있습니다. 그때:

```cmd
python visualization/export_radial_graph.py --from-tree visualization/output/radial_graph_tree.json --no-gzip
```

## Gephi (무료, 추천)

1. https://gephi.org 설치
2. **방법 A — GEXF**  
   `File` → `Open` → `radial_graph.gexf` (압축 해제한 파일)
3. **방법 B — CSV (대용량에 안정적)**  
   - `Data Laboratory` → `Import Spreadsheet` → `radial_graph_nodes.csv` (Nodes table)  
   - 다시 Import → `radial_graph_edges.csv` (Edges table, Source/Target)
4. `Overview` 탭 → `Layout`  
   - **Radial Axis Layout** 또는 **Tree Layout**  
   - Level 컬럼이 있으면 레벨/깊이 기준으로 방사형에 가깝게 배치
5. `Appearance` → `Nodes` → `Color` → `Level` 또는 `Type` 으로 구분

메모리: 노드 150만 개면 **RAM 16GB+** 권장. 느리면 `radial_graph_by_company` 폴더에서 **회사 하나씩** 열기.

## Cytoscape

1. https://cytoscape.org  
2. `File` → `Import` → `Table from File` → nodes CSV  
3. `File` → `Import` → `Network from File` → edges CSV (Source, Target)  
4. `Layout` → `Circular Layout` / `Hierarchy Layout`

## yEd

`File` → `Open` → `radial_graph.gexf` → `Layout` → `Radial` / `Tree`

## 데이터 다시 만들기

```cmd
cd c:\\Users\\rbs01\\Desktop\\ne4j_cursor
python visualization\\generate_radial_graph.py
python visualization\\export_radial_graph.py --from-tree visualization/output/radial_graph_tree.json --shard-companies
```
"""


if __name__ == "__main__":
    main()
