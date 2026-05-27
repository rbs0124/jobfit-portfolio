"""
원형 방사형 그래프 (D3 radial tree) — JobFit → 회사 → 직무 → 스택
계층(위→아래) 아님. 브라우저에서 radial_graph.html 로 연다.

  python visualization/generate_radial_design.py
  python visualization/generate_radial_design.py --company "3M"
  python visualization/generate_radial_design.py --max-jobs 420
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VIS_DIR = Path(__file__).resolve().parent
if str(VIS_DIR) not in sys.path:
    sys.path.insert(0, str(VIS_DIR))

from data_source import ROOT_LABEL
from generate_radial_graph import build_tree_company_job_skill, company_color, unique_job_label

OUTPUT_DIR = VIS_DIR / "output"
TREE_PATH = OUTPUT_DIR / "radial_graph_tree.json"


def load_tree(max_jobs: int = 0, offline: bool = True) -> dict:
    """기본: pkl에서 직접 빌드 (거대 radial_graph_tree.json 회피)."""
    if max_jobs > 0 or not TREE_PATH.exists():
        from data_source import fetch_rows_radial_all

        rows = fetch_rows_radial_all(
            offline=offline,
            max_jobs=max_jobs,
            max_skills_per_job=0,
        )
        print(f"  REQUIRES {len(rows)}행 (max_jobs={max_jobs or '전체'})")
        return build_tree_company_job_skill(rows)
    with open(TREE_PATH, encoding="utf-8") as f:
        return json.load(f)


def prune_skills(node: dict, max_per_job: int) -> None:
    for job in node.get("children", []):
        ch = job.get("children", [])
        if max_per_job > 0 and len(ch) > max_per_job:
            job["children"] = ch[:max_per_job]


def subtree_company(tree: dict, company: str, max_jobs: int, max_skills: int) -> dict:
    match = None
    for c in tree.get("children", []):
        if c.get("name", "").lower() == company.lower():
            match = c
            break
    if not match:
        names = [c.get("name") for c in tree.get("children", [])[:20]]
        raise SystemExit(f"회사 없음: {company}\n예: {names}...")

    jobs = match.get("children", [])
    if max_jobs > 0 and len(jobs) > max_jobs:
        jobs = jobs[:max_jobs]
    co = {
        "name": match["name"],
        "type": "company",
        "color": match.get("color") or company_color(match["name"]),
        "children": jobs,
    }
    prune_skills(co, max_skills)
    return {
        "name": ROOT_LABEL,
        "type": "root",
        "color": "#38bdf8",
        "children": [co],
    }


def build_overview(tree: dict, top_companies: int, jobs_per_co: int, skills_per_job: int) -> dict:
    companies = sorted(
        tree.get("children", []),
        key=lambda c: len(c.get("children", [])),
        reverse=True,
    )[:top_companies]

    children = []
    for c in companies:
        jobs = c.get("children", [])[:jobs_per_co]
        co = {
            "name": c.get("name"),
            "type": "company",
            "color": c.get("color") or company_color(c.get("name", "")),
            "children": [],
        }
        for j in jobs:
            skills = j.get("children", [])[:skills_per_job]
            co["children"].append(
                {
                    "name": j.get("name"),
                    "type": "job",
                    "job_id": j.get("job_id"),
                    "category": j.get("category"),
                    "color": co["color"],
                    "children": skills,
                }
            )
        children.append(co)

    return {
        "name": ROOT_LABEL,
        "type": "root",
        "color": "#38bdf8",
        "children": children,
    }


def count_nodes(tree: dict) -> int:
    n = 1
    for c in tree.get("children", []):
        n += 1
        for j in c.get("children", []):
            n += 1
            n += len(j.get("children", []))
    return n


def write_design_html(tree: dict, path: Path, subtitle: str) -> None:
    payload = json.dumps(tree, ensure_ascii=False)
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <title>JobFit 원형 방사형 — {subtitle}</title>
  <script src="https://d3js.org/d3.v7.min.js"></script>
  <style>
    * {{ margin: 0; box-sizing: border-box; }}
    body {{
      background: radial-gradient(ellipse at 50% 45%, #0c1929 0%, #030712 70%);
      color: #e2e8f0;
      font-family: "Segoe UI", system-ui, sans-serif;
      overflow: hidden;
    }}
    .hud {{
      position: fixed; top: 12px; left: 14px; z-index: 10;
      pointer-events: none;
    }}
    .hud h1 {{ font-size: 1rem; font-weight: 700; color: #f8fafc; }}
    .hud p {{ font-size: 11px; color: #94a3b8; margin-top: 4px; }}
    #viz {{ width: 100vw; height: 100vh; cursor: grab; }}
    #viz:active {{ cursor: grabbing; }}
    .tip {{
      position: fixed; padding: 10px 14px; border-radius: 10px;
      background: rgba(2, 6, 23, 0.92); border: 1px solid #f59e0b55;
      font-size: 12px; pointer-events: none; opacity: 0; z-index: 20;
      max-width: 340px; box-shadow: 0 8px 32px #0008;
    }}
    .legend {{
      position: fixed; bottom: 14px; left: 14px; font-size: 11px; color: #64748b;
    }}
  </style>
</head>
<body>
  <div class="hud">
    <h1>원형 방사형 — JOBFIT → 회사 → 직무 → 스택</h1>
    <p>{subtitle} · 휠 확대/축소 · 드래그 이동 (계층 그래프 아님)</p>
  </div>
  <div id="viz"></div>
  <div class="tip" id="tip"></div>
  <div class="legend">중심 JOBFIT · 1링 회사 · 2링 직무 · 3링 스택 — 원형 트리</div>
  <script>
    const treeData = {payload};
    const width = Math.min(window.innerWidth, window.innerHeight) * 0.96;
    const radius = width / 2 - 50;

    const root = d3.hierarchy(treeData)
      .sum(d => (!d.children || !d.children.length) ? 1 : 0)
      .sort((a, b) => d3.ascending(a.data.name, b.data.name));

    const treeLayout = d3.tree()
      .size([2 * Math.PI, radius])
      .separation((a, b) => {{
        const da = a.depth, db = b.depth;
        if (da === 3 || db === 3) return 1.4 / Math.max(da, 1);
        if (da === 2 || db === 2) return 2.0 / Math.max(da, 1);
        return (a.parent === b.parent ? 2.2 : 3.0) / Math.max(da, 1);
      }});
    treeLayout(root);
    const RINGS = [0, radius * 0.2, radius * 0.5, radius * 0.86];
    root.each(d => {{ d.y = RINGS[d.depth] ?? radius * 0.9; }});

    const svg = d3.select("#viz").append("svg")
      .attr("viewBox", [-width/2, -width/2, width, width]);
    const defs = svg.append("defs");
    const glow = defs.append("filter").attr("id", "glow");
    glow.append("feGaussianBlur").attr("stdDeviation", "6").attr("result", "b");
    const m = glow.append("feMerge");
    m.append("feMergeNode").attr("in", "b");
    m.append("feMergeNode").attr("in", "SourceGraphic");

    const g = svg.append("g");
    RINGS.slice(1).forEach(t => {{
      g.append("circle").attr("r", t)
        .attr("fill", "none").attr("stroke", "#1e3a5f")
        .attr("stroke-opacity", 0.55).attr("stroke-width", 0.8);
    }});

    const linkGen = d3.linkRadial().angle(d => d.x).radius(d => d.y);
    g.append("g").attr("fill", "none").selectAll("path")
      .data(root.links()).join("path")
      .attr("d", linkGen)
      .attr("stroke", d => {{
        let n = d.target;
        while (n && n.depth > 1) n = n.parent;
        return (n && n.data.color) ? n.data.color : "#d97706";
      }})
      .attr("stroke-opacity", 0.55)
      .attr("stroke-width", d => Math.max(0.4, 2.8 - d.target.depth * 0.6));

    const node = g.append("g").selectAll("g")
      .data(root.descendants()).join("g")
      .attr("transform", d => `rotate(${{(d.x * 180 / Math.PI) - 90}}) translate(${{d.y}},0)`);

    node.append("circle")
      .attr("r", d => {{
        if (d.depth === 0) return 28;
        if (d.depth === 1) return 7;
        if (d.depth === 2) return 4;
        return 2.2;
      }})
      .attr("fill", d => {{
        if (d.depth === 0) return "#0ea5e9";
        if (d.depth === 3) return "#fbbf24";
        return d.data.color || "#f59e0b";
      }})
      .attr("stroke", d => d.depth === 0 ? "#7dd3fc" : d.depth === 3 ? "#fef08a" : "none")
      .attr("stroke-width", d => d.depth === 0 ? 2.5 : 0.5)
      .attr("filter", d => d.depth === 0 ? "url(#glow)" : null)
      .attr("opacity", d => d.depth === 3 ? 0.92 : 1);

    const labelLayer = g.append("g").attr("class", "labels")
      .selectAll("g")
      .data(root.descendants())
      .join("g")
      .attr("transform", d => `rotate(${{(d.x * 180 / Math.PI) - 90}}) translate(${{d.y}},0)`);

    labelLayer.append("text")
      .attr("dy", "0.35em")
      .attr("x", d => {{
        const pad = d.depth === 0 ? 0 : d.depth === 3 ? 5 : 9;
        return d.x < Math.PI ? pad : -pad;
      }})
      .attr("text-anchor", d => d.depth === 0 ? "middle" : (d.x < Math.PI ? "start" : "end"))
      .attr("transform", d => d.depth > 0 && d.x >= Math.PI ? "rotate(180)" : null)
      .attr("fill", d => d.depth === 0 ? "#f0f9ff" : d.depth === 3 ? "#fde68a" : "#e2e8f0")
      .attr("font-size", d => d.depth === 0 ? "12px" : d.depth === 1 ? "11px" : d.depth === 2 ? "9px" : "8px")
      .attr("font-weight", d => d.depth <= 1 ? "700" : "500")
      .attr("stroke", "#020617")
      .attr("stroke-width", 2)
      .attr("paint-order", "stroke fill")
      .attr("pointer-events", "none")
      .text(d => {{
        if (d.depth === 0) return "JOBFIT";
        const n = (d.data && d.data.name) ? String(d.data.name) : "";
        return n || d.data.type || "";
      }});

    const tip = document.getElementById("tip");
    const kind = {{ root: "플랫폼", company: "회사", job: "직무", skill: "스택" }};
    node.on("mouseenter", (ev, d) => {{
      let x = d.data.job_id ? `<br/>ID: ${{d.data.job_id}}` : "";
      if (d.data.category) x += `<br/>직군: ${{d.data.category}}`;
      tip.style.opacity = 1;
      tip.innerHTML = `<strong>${{d.data.name}}</strong><br/>${{kind[d.data.type] || ""}}${{x}}`;
    }}).on("mousemove", ev => {{
      tip.style.left = (ev.clientX + 14) + "px";
      tip.style.top = (ev.clientY + 14) + "px";
    }}).on("mouseleave", () => tip.style.opacity = 0);

    const zoom = d3.zoom().scaleExtent([0.15, 6]).on("zoom", ev => g.attr("transform", ev.transform));
    svg.call(zoom);
    svg.call(zoom.transform, d3.zoomIdentity.scale(0.92));
  </script>
</body>
</html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    print(f"  {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="발표용 방사형 HTML (디자인)")
    parser.add_argument("--company", help="회사명 (한 곳 전체 구조)")
    parser.add_argument("--overview", action="store_true", help="상위 회사 N개 요약")
    parser.add_argument("--top-companies", type=int, default=20)
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=420,
        help="포함 공고 수 (0=전체, 기본 420≈1700엣지)",
    )
    parser.add_argument("--online", action="store_true", help="Neo4j에서 읽기 (기본: pkl)")
    parser.add_argument("--use-tree-json", action="store_true", help="radial_graph_tree.json 사용")
    parser.add_argument("--max-skills-per-job", type=int, default=12)
    parser.add_argument("--jobs-per-co", type=int, default=6, help="overview용")
    args = parser.parse_args()

    print("트리 로드...")
    offline = not args.online

    if args.company:
        from data_source import fetch_rows_radial_all

        rows = fetch_rows_radial_all(offline=offline, max_jobs=0, max_skills_per_job=0)
        co = args.company.strip().lower()
        rows = [
            r
            for r in rows
            if str(r.get("company", "")).strip().lower() == co
        ]
        if not rows:
            raise SystemExit(f"회사 데이터 없음: {args.company}")
        print(f"  {args.company} REQUIRES {len(rows)}행")
        sub = build_tree_company_job_skill(rows)
        prune_skills(sub, args.max_skills_per_job)
        stem = "radial_graph"
        subtitle = f"회사: {args.company} · 원형 방사형"
    elif args.overview:
        tree = load_tree(max_jobs=0 if args.use_tree_json else args.max_jobs, offline=offline)
        sub = build_overview(
            tree,
            args.top_companies,
            args.jobs_per_co,
            args.max_skills_per_job,
        )
        stem = "radial_design_overview"
        subtitle = f"상위 {args.top_companies}개 회사 요약"
    else:
        tree = load_tree(
            max_jobs=0 if args.use_tree_json else args.max_jobs, offline=offline
        )
        sub = tree
        stem = "radial_graph"
        subtitle = f"공고 {args.max_jobs}건 · 원형 방사형"

    n = count_nodes(sub)
    print(f"  노드 {n}개 → HTML 생성")
    if n > 8000:
        print("  경고: 노드 많음. --max-jobs 줄이세요.")

    out = OUTPUT_DIR / f"{stem}.html"
    write_design_html(sub, out, subtitle)
    print(f"완료 → 원형 방사형: {out}")
    if stem == "radial_graph":
        print("  (계층 그래프 hierarchy_graph*.html 과 다름)")


if __name__ == "__main__":
    main()
