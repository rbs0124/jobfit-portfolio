"""
방사형 트리: JobFit(중심) → 회사 → 직무(공고) → 스택(스킬)
전체 Neo4j REQUIRES 데이터 사용 (기본 제한 없음)

실행:
  python visualization/generate_radial_graph.py
  python visualization/generate_radial_graph.py --max-jobs 100   # 미리보기만
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

VIS_DIR = Path(__file__).resolve().parent
if str(VIS_DIR) not in sys.path:
    sys.path.insert(0, str(VIS_DIR))

from data_source import ROOT_LABEL, fetch_rows_radial_all

OUTPUT_DIR = VIS_DIR / "output"


def company_color(name: str) -> str:
    h = int(hashlib.md5(name.encode("utf-8")).hexdigest()[:8], 16) % 360
    return f"hsl({h}, 72%, 58%)"


def unique_job_label(title: str, category: str, job_id: str, max_len: int = 44) -> str:
    """같은 직무명이라도 job_id로 구분."""
    t = (title or "").strip() or "공고"
    short = job_id[-8:] if len(job_id) > 8 else job_id
    cat = (category or "").strip()
    base = f"{t} [{short}]"
    if cat and cat not in base:
        base = f"{base} · {cat}"
    if len(base) > max_len:
        return base[: max_len - 1] + "…"
    return base


def build_tree_company_job_skill(rows: list[dict]) -> dict:
    """
    JobFit → 회사 → 직무(job_id별 고유) → 스킬(leaf)
    """
    root: dict = {
        "name": ROOT_LABEL,
        "type": "root",
        "color": "#38bdf8",
        "children": [],
    }
    companies: dict[str, dict] = {}
    jobs: dict[tuple[str, str], dict] = {}
    skill_seen: dict[tuple[str, str, str], bool] = {}

    for r in rows:
        company = str(r.get("company", "미분류")).strip() or "미분류"
        job_id = str(r.get("job_id", "")).strip()
        skill = str(r.get("skill", "")).strip()
        if not job_id or not skill:
            continue

        sk = (company, job_id, skill)
        if sk in skill_seen:
            continue
        skill_seen[sk] = True

        color = company_color(company)
        if company not in companies:
            companies[company] = {
                "name": company,
                "type": "company",
                "color": color,
                "children": [],
            }
            root["children"].append(companies[company])

        jkey = (company, job_id)
        if jkey not in jobs:
            jnode = {
                "name": unique_job_label(
                    str(r.get("title", "")),
                    str(r.get("category", "")),
                    job_id,
                ),
                "type": "job",
                "job_id": job_id,
                "category": str(r.get("category", "")),
                "color": color,
                "children": [],
            }
            jobs[jkey] = jnode
            companies[company]["children"].append(jnode)

        jobs[jkey]["children"].append(
            {"name": skill, "type": "skill", "color": color}
        )

    root["children"].sort(key=lambda c: c["name"])
    for c in root["children"]:
        c["children"].sort(key=lambda j: j["name"])
        for j in c["children"]:
            j["children"].sort(key=lambda s: s["name"])

    return root


def count_stats(tree: dict) -> dict:
    n_company = len(tree.get("children", []))
    n_job = sum(len(c.get("children", [])) for c in tree.get("children", []))
    n_skill = sum(
        len(j.get("children", []))
        for c in tree.get("children", [])
        for j in c.get("children", [])
    )
    return {"companies": n_company, "jobs": n_job, "skills": n_skill}


def write_html(tree: dict, stats: dict, path: Path, show_skill_labels: bool) -> None:
    title = "JobFit → 회사 → 직무 → 스택 (전체 데이터)"
    payload = json.dumps(tree, ensure_ascii=False)
    show_labels = "true" if show_skill_labels else "false"
    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <title>{title}</title>
  <script src="https://d3js.org/d3.v7.min.js"></script>
  <style>
    * {{ margin: 0; box-sizing: border-box; }}
    body {{
      background: radial-gradient(ellipse at center, #0f172a 0%, #020617 72%);
      color: #e2e8f0;
      font-family: "Segoe UI", system-ui, sans-serif;
      overflow: hidden;
    }}
    h1 {{
      position: fixed; top: 10px; left: 14px; z-index: 10;
      font-size: 0.9rem; font-weight: 600;
    }}
    .stats {{
      position: fixed; top: 34px; left: 14px; font-size: 11px; color: #94a3b8; z-index: 10;
    }}
    #viz {{ width: 100vw; height: 100vh; cursor: grab; }}
    #viz:active {{ cursor: grabbing; }}
    .tooltip {{
      position: fixed; padding: 8px 12px; border-radius: 8px;
      background: rgba(15, 23, 42, 0.95); border: 1px solid #475569;
      font-size: 12px; pointer-events: none; opacity: 0; z-index: 20; max-width: 320px;
    }}
    .legend {{
      position: fixed; bottom: 12px; left: 14px; font-size: 11px; color: #64748b;
    }}
  </style>
</head>
<body>
  <h1>{title}</h1>
  <div class="stats">회사 {stats['companies']} · 직무 {stats['jobs']} · 스택 {stats['skills']}</div>
  <div id="viz"></div>
  <div class="tooltip" id="tip"></div>
  <div class="legend">중심 JobFit → 1링 회사 → 2링 직무 → 3링 스택 · 드래그 회전 · 휠 확대</div>
  <script>
    const treeData = {payload};
    const showSkillLabels = {show_labels};

    const width = Math.min(window.innerWidth, window.innerHeight) * 0.98;
    const radius = width / 2 - 40;

    const root = d3.hierarchy(treeData)
      .sum(d => (d.children && d.children.length) ? 0 : 1)
      .sort((a, b) => d3.ascending(a.data.name, b.data.name));

    const treeLayout = d3.tree()
      .size([2 * Math.PI, radius])
      .separation((a, b) => {{
        if (a.depth === 3 || b.depth === 3) return 0.8 / Math.max(a.depth, 1);
        return (a.parent === b.parent ? 1.2 : 1.8) / Math.max(a.depth, 1);
      }});

    treeLayout(root);

    const svg = d3.select("#viz").append("svg")
      .attr("viewBox", [-width/2, -width/2, width, width]);

    const defs = svg.append("defs");
    const glow = defs.append("filter").attr("id", "glow");
    glow.append("feGaussianBlur").attr("stdDeviation", "5").attr("result", "b");
    const m = glow.append("feMerge");
    m.append("feMergeNode").attr("in", "b");
    m.append("feMergeNode").attr("in", "SourceGraphic");

    const g = svg.append("g");
    [0.25, 0.5, 0.75, 1.0].forEach((t, i) => {{
      g.append("circle").attr("r", radius * t).attr("fill", "none")
        .attr("stroke", "#334155").attr("stroke-opacity", 0.45).attr("stroke-width", 0.7);
    }});

    const linkGen = d3.linkRadial().angle(d => d.x).radius(d => d.y);

    g.append("g").attr("fill", "none").selectAll("path")
      .data(root.links()).join("path")
      .attr("d", linkGen)
      .attr("stroke", d => {{
        let n = d.target;
        while (n && n.depth > 1) n = n.parent;
        return (n && n.data.color) ? n.data.color : "#64748b";
      }})
      .attr("stroke-opacity", 0.42)
      .attr("stroke-width", d => Math.max(0.35, 2.5 - d.target.depth * 0.55));

    const node = g.append("g").selectAll("g")
      .data(root.descendants()).join("g")
      .attr("transform", d => `rotate(${{(d.x * 180 / Math.PI) - 90}}) translate(${{d.y}},0)`);

    node.append("circle")
      .attr("r", d => d.depth === 0 ? 24 : d.depth === 1 ? 6 : d.depth === 2 ? 3.5 : 2)
      .attr("fill", d => d.data.color || "#94a3b8")
      .attr("stroke", d => d.depth === 0 ? "#bae6fd" : "none")
      .attr("stroke-width", 2)
      .attr("filter", d => d.depth === 0 ? "url(#glow)" : null);

    node.filter(d => d.depth === 0).append("text")
      .attr("dy", "0.35em").attr("text-anchor", "middle")
      .attr("fill", "#f0f9ff").attr("font-size", "10px").attr("font-weight", "700")
      .text("JOBFIT");

    node.filter(d => d.depth === 1).append("text")
      .attr("dy", "0.32em")
      .attr("x", d => d.x < Math.PI ? 10 : -10)
      .attr("text-anchor", d => d.x < Math.PI ? "start" : "end")
      .attr("transform", d => d.x >= Math.PI ? "rotate(180)" : null)
      .attr("fill", "#e2e8f0").attr("font-size", "9px").attr("font-weight", "600")
      .text(d => d.data.name.length > 22 ? d.data.name.slice(0, 21) + "…" : d.data.name);

    node.filter(d => d.depth === 2).append("text")
      .attr("dy", "0.32em")
      .attr("x", d => d.x < Math.PI ? 7 : -7)
      .attr("text-anchor", d => d.x < Math.PI ? "start" : "end")
      .attr("transform", d => d.x >= Math.PI ? "rotate(180)" : null)
      .attr("fill", "#cbd5e1").attr("font-size", "7px")
      .text(d => d.data.name.length > 32 ? d.data.name.slice(0, 31) + "…" : d.data.name);

    if (showSkillLabels) {{
      node.filter(d => d.depth === 3).append("text")
        .attr("dy", "0.32em")
        .attr("x", d => d.x < Math.PI ? 4 : -4)
        .attr("text-anchor", d => d.x < Math.PI ? "start" : "end")
        .attr("transform", d => d.x >= Math.PI ? "rotate(180)" : null)
        .attr("fill", "#94a3b8").attr("font-size", "6px")
        .text(d => d.data.name.length > 16 ? d.data.name.slice(0, 15) + "…" : d.data.name);
    }}

    const tip = document.getElementById("tip");
    const kindKo = {{ root: "플랫폼", company: "회사", job: "직무", skill: "스택" }};
    node.on("mouseenter", (ev, d) => {{
      let extra = "";
      if (d.data.job_id) extra = `<br/>ID: ${{d.data.job_id}}`;
      if (d.data.category) extra += `<br/>직군: ${{d.data.category}}`;
      tip.style.opacity = 1;
      tip.innerHTML = `<strong>${{d.data.name}}</strong><br/>${{kindKo[d.data.type] || d.data.type}}${{extra}}`;
    }}).on("mousemove", ev => {{
      tip.style.left = (ev.clientX + 12) + "px";
      tip.style.top = (ev.clientY + 12) + "px";
    }}).on("mouseleave", () => tip.style.opacity = 0);

    svg.call(d3.zoom().scaleExtent([0.15, 4]).on("zoom", ev => g.attr("transform", ev.transform)));
  </script>
</body>
</html>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    print(f"  {path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="JobFit → 회사 → 직무 → 스택 방사형 (전체 데이터)"
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=0,
        help="0=전체 (기본). 미리보기만 할 때 예: 80",
    )
    parser.add_argument("--max-skills-per-job", type=int, default=0)
    parser.add_argument("--stem", default="radial_graph")
    parser.add_argument(
        "--html",
        action="store_true",
        help="브라우저 HTML (소량만 권장, 전체는 Gephi보내기)",
    )
    parser.add_argument(
        "--no-export-gephi",
        action="store_false",
        dest="export_gephi",
        help="GEXF/CSV보내기 생략",
    )
    parser.set_defaults(export_gephi=True)
    parser.add_argument(
        "--shard-companies",
        action="store_true",
        help="회사별 GEXF 분할 (Gephi용)",
    )
    args = parser.parse_args()

    rows = fetch_rows_radial_all(
        offline=args.offline,
        max_jobs=args.max_jobs,
        max_skills_per_job=args.max_skills_per_job,
    )
    if not rows:
        raise SystemExit("데이터 0건")

    tree = build_tree_company_job_skill(rows)
    stats = count_stats(tree)
    print(
        f"  REQUIRES {len(rows)}행 → "
        f"회사 {stats['companies']} · 직무 {stats['jobs']} · 스택 leaf {stats['skills']}"
    )

    if stats["skills"] > 15000:
        print("  경고: 스택이 많아 브라우저가 느릴 수 있습니다. --max-jobs 로 줄여보세요.")

    stem = args.stem
    out_json = OUTPUT_DIR / f"{stem}_tree.json"
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(tree, f, ensure_ascii=False)
    print(f"  {out_json}")

    if args.export_gephi:
        from export_radial_graph import export_csv, export_gexf, export_company_shards

        gzip_out = (
            stats["companies"] + stats["jobs"] + stats["skills"] + 1
        ) > 8000
        print("Gephi/Cytoscape용보내기...")
        export_csv(
            tree,
            OUTPUT_DIR / f"{stem}_nodes.csv",
            OUTPUT_DIR / f"{stem}_edges.csv",
            gzip_out=gzip_out,
        )
        export_gexf(tree, OUTPUT_DIR / f"{stem}.gexf", gzip_out=gzip_out)
        if args.shard_companies:
            export_company_shards(tree, OUTPUT_DIR / f"{stem}_by_company")
        guide = OUTPUT_DIR / "RADIAL_VIEW_GEPHI.md"
        from export_radial_graph import GEPHI_GUIDE

        guide.write_text(GEPHI_GUIDE, encoding="utf-8")
        print(f"  {guide}")
        print("  → Gephi에서 열기 (RADIAL_VIEW_GEPHI.md 참고)")

    if args.html:
        if stats["jobs"] + stats["skills"] > 5000:
            print(
                "  경고: 노드가 많아 HTML이 멈출 수 있습니다. Gephi보내기를 사용하세요."
            )
        show_skill_labels = stats["skills"] <= 1200
        write_html(tree, stats, OUTPUT_DIR / f"{stem}.html", show_skill_labels)
        print("  → radial_graph.html")
    else:
        print("  HTML 생략 (전체 데이터는 export된 GEXF/CSV 사용)")

    print("완료")


if __name__ == "__main__":
    main()
