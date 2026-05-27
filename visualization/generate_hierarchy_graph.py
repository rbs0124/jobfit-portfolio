"""
Sunburst와 동일 계층을 노드·엣지 그래프로 출력 (읽기 전용).

산출물 (visualization/output/):
  - hierarchy_nodes.json
  - hierarchy_edges.json
  - hierarchy_graph.json   # vis-network용 { nodes, edges }
  - hierarchy_graph.html   # 브라우저에서 바로 확인

실행:
  python visualization/generate_hierarchy_graph.py
  python visualization/generate_hierarchy_graph.py --offline
  python visualization/generate_hierarchy_graph.py --mode company
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VIS_DIR = Path(__file__).resolve().parent
if str(VIS_DIR) not in sys.path:
    sys.path.insert(0, str(VIS_DIR))

from data_source import ROOT_LABEL, fetch_rows
from generate_radial_graph import unique_job_label
OUTPUT_DIR = VIS_DIR / "output"

# vis-network 그룹 색 (직군별)
CATEGORY_COLORS = {
    "Backend": "#fbbf24",
    "Frontend": "#4ade80",
    "ML/AI": "#38bdf8",
    "DevOps": "#a78bfa",
    "Data": "#fb923c",
    "Mobile": "#f472b6",
    "Security": "#86efac",
    "Unknown": "#94a3b8",
}


def _mid_key(mode: str, row: dict) -> str:
    if mode == "company":
        return str(row.get("company", "Unknown")).strip() or "Unknown"
    return str(row.get("category", "Unknown")).strip() or "Unknown"


def build_graph(rows: list[dict], mode: str) -> tuple[list[dict], list[dict]]:
    """
    계층: root → mid(직군/기업) → job → skill
    스킬 노드는 이름 기준 1개로 통합 (여러 공고가 같은 스킬을 요구하면 엣지 여러 개).
    """
    nodes_map: dict[str, dict] = {}
    edges: list[dict] = []
    edge_keys: set[tuple[str, str, str]] = set()

    def add_node(nid: str, label: str, ntype: str, level: int, group: str = "") -> None:
        if nid in nodes_map:
            return
        color = CATEGORY_COLORS.get(group, "#64748b") if ntype == "category" else None
        node = {
            "id": nid,
            "label": label,
            "type": ntype,
            "level": level,
            "group": group or ntype,
        }
        if color:
            node["color"] = color
        nodes_map[nid] = node

    def add_edge(frm: str, to: str, rel: str) -> None:
        key = (frm, to, rel)
        if key in edge_keys:
            return
        edge_keys.add(key)
        edges.append({"from": frm, "to": to, "type": rel, "label": rel})

    root_id = "root:jobfit"
    add_node(root_id, ROOT_LABEL, "root", 0, "root")

    for r in rows:
        skill = str(r.get("skill", "")).strip()
        if not skill:
            continue

        mid = _mid_key(mode, r)
        job_id = str(r.get("job_id", "")).strip()
        if not job_id:
            continue

        mid_id = f"{'company' if mode == 'company' else 'category'}:{mid}"
        job_nid = f"job:{job_id}"
        skill_nid = f"skill:{skill}"

        jlabel = unique_job_label(
            str(r.get("title", "")),
            str(r.get("category", "")),
            job_id,
            max_len=52,
        )

        add_node(mid_id, mid, "category" if mode == "category" else "company", 1, mid)
        add_node(job_nid, jlabel, "job", 2, mid)
        add_node(skill_nid, skill, "skill", 3, mid)

        add_edge(root_id, mid_id, "HAS_" + ("CATEGORY" if mode == "category" else "COMPANY"))
        add_edge(mid_id, job_nid, "HAS_JOB")
        add_edge(job_nid, skill_nid, "REQUIRES")

    nodes = sorted(nodes_map.values(), key=lambda n: (n["level"], n["label"]))
    return nodes, edges


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  {path}")


def write_html(path: Path, graph: dict, mode: str) -> None:
    title = "JobFit 계층 그래프 — 직군→공고→스킬" if mode == "category" else "JobFit 계층 그래프 — 기업→공고→스킬"
    payload = json.dumps(graph, ensure_ascii=False)
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <title>{title}</title>
  <script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
  <style>
    * {{ margin: 0; box-sizing: border-box; }}
    body {{ background: #0a0e1a; color: #e2e8f0; font-family: system-ui, sans-serif; }}
    h1 {{ padding: 12px 16px; font-size: 1rem; font-weight: 600; }}
    #graph {{ width: 100vw; height: calc(100vh - 48px); }}
  </style>
</head>
<body>
  <h1>{title}</h1>
  <div id="graph"></div>
  <script>
    const data = {payload};
    const nodes = new vis.DataSet(data.nodes.map(n => {{
      const fs = n.type === 'root' ? 16 : n.type === 'skill' ? 11 : 13;
      return {{
        id: n.id,
        label: n.label || n.id,
        title: n.label,
        level: n.level,
        group: n.group,
        color: n.color ? {{ background: n.color, border: n.color }} : undefined,
        font: {{ color: '#f8fafc', size: fs, face: 'Segoe UI', strokeWidth: 2, strokeColor: '#0f172a' }},
        shape: n.type === 'root' ? 'dot' : (n.type === 'skill' ? 'dot' : 'box'),
        size: n.type === 'root' ? 30 : (n.type === 'skill' ? 10 : 16),
      }};
    }}));
    const edges = new vis.DataSet(data.edges.map(e => ({{
      from: e.from,
      to: e.to,
      arrows: 'to',
      color: {{ color: '#475569', highlight: '#818cf8' }},
      width: 1,
      smooth: {{ type: 'cubicBezier' }},
    }})));
    const container = document.getElementById('graph');
    const network = new vis.Network(container, {{ nodes, edges }}, {{
      layout: {{
        hierarchical: {{
          enabled: true,
          direction: 'UD',
          sortMethod: 'directed',
          levelSeparation: 120,
          nodeSpacing: 100,
          treeSpacing: 140,
        }},
      }},
      physics: false,
      nodes: {{ font: {{ size: 14, color: '#f8fafc' }} }},
      interaction: {{ hover: true, tooltipDelay: 80, zoomView: true }},
      configure: {{ enabled: false }},
    }});
  </script>
</body>
</html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    print(f"  {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="JobFit 계층 → 노드/엣지 JSON + HTML")
    parser.add_argument(
        "--mode",
        choices=["category", "company"],
        default="company",
        help="company: JobFit→회사→직무→스택 (발표 추천)",
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--stem", default="hierarchy_graph")
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=420,
        help="최대 공고 수 (0=전체 pkl, 기본 420≈발표용 ~1700엣지)",
    )
    parser.add_argument(
        "--max-skills-per-job",
        type=int,
        default=12,
        help="공고당 최대 스킬 수 (0=제한 없음, 기본 12)",
    )
    args = parser.parse_args()

    rows = fetch_rows(
        args.mode,
        offline=args.offline,
        max_jobs=args.max_jobs,
        max_skills_per_job=args.max_skills_per_job,
    )
    if not rows:
        raise SystemExit("데이터 0건 — Neo4j REQUIRES 또는 pkl을 확인하세요.")
    print(f"  REQUIRES 행: {len(rows)}")

    nodes, edges = build_graph(rows, args.mode)
    graph = {"nodes": nodes, "edges": edges, "meta": {"mode": args.mode, "root": ROOT_LABEL}}

    stem = args.stem
    if args.mode == "company":
        stem = f"{stem}_company"

    print(f"노드 {len(nodes)}개, 엣지 {len(edges)}개")
    write_json(OUTPUT_DIR / f"{stem}_nodes.json", nodes)
    write_json(OUTPUT_DIR / f"{stem}_edges.json", edges)
    write_json(OUTPUT_DIR / f"{stem}.json", graph)
    write_html(OUTPUT_DIR / f"{stem}.html", graph, args.mode)
    print("완료. hierarchy_graph.html 을 브라우저에서 여세요.")


if __name__ == "__main__":
    main()
