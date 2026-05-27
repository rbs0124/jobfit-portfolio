"""
JobFit Neo4j 데이터 → 방사형 계층(Sunburst) 시각화 (읽기 전용)

프로젝트 src/api/DB 코드는 수정하지 않습니다.
상위 폴더 .env 의 NEO4J_* 만 읽어서 MATCH 조회 후 HTML/PNG 생성.

실행 (프로젝트 루트 또는 visualization 폴더에서):
  pip install -r visualization/requirements.txt
  python visualization/generate_sunburst.py
  python visualization/generate_sunburst.py --mode company --png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px

VIS_DIR = Path(__file__).resolve().parent
if str(VIS_DIR) not in sys.path:
    sys.path.insert(0, str(VIS_DIR))

from data_source import ROOT_LABEL, fetch_rows, job_label

OUTPUT_DIR = VIS_DIR / "output"


def build_sunburst_df(rows: list[dict], mode: str) -> pd.DataFrame:
    if not rows:
        raise RuntimeError("Neo4j에서 REQUIRES 관계 행이 0건입니다. 그래프 시드/Phase2 적재를 확인하세요.")

    records = []
    for r in rows:
        skill = str(r.get("skill", "")).strip()
        if not skill:
            continue
        job_id = str(r.get("job_id", ""))
        title = str(r.get("title", ""))
        company = str(r.get("company", ""))
        job_lbl = job_label(title, company, job_id)

        if mode == "company":
            mid = str(r.get("company", "Unknown")).strip() or "Unknown"
            path_mid = mid
        else:
            path_mid = str(r.get("category", "Unknown")).strip() or "Unknown"

        records.append(
            {
                "root": ROOT_LABEL,
                "mid": path_mid,
                "job": job_lbl,
                "skill": skill,
                "weight": 1,
            }
        )

    df = pd.DataFrame(records)
    # 동일 (mid, job, skill) 중복 제거
    df = df.drop_duplicates(subset=["root", "mid", "job", "skill"])
    return df


def make_figure(df: pd.DataFrame, mode: str, title_suffix: str):
    mid_name = "직군" if mode == "category" else "기업"
    fig = px.sunburst(
        df,
        path=["root", "mid", "job", "skill"],
        values="weight",
        color="mid",
        color_discrete_sequence=px.colors.qualitative.Pastel,
        title=f"JobFit 데이터 전체 구조 — {title_suffix} → 공고 → 스킬",
    )
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0a0e1a",
        plot_bgcolor="#0a0e1a",
        font=dict(color="#e2e8f0", size=12),
        margin=dict(t=60, l=10, r=10, b=10),
        sunburstcolorway=px.colors.qualitative.Dark24,
    )
    fig.update_traces(
        insidetextorientation="radial",
        textfont_size=11,
        hovertemplate=f"<b>%{{label}}</b><br>{mid_name} 계층 · 항목 수 %{{value}}<extra></extra>",
    )
    return fig


def save_outputs(fig, stem: str, write_png: bool) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    html_path = OUTPUT_DIR / f"{stem}.html"
    fig.write_html(str(html_path), include_plotlyjs="cdn")
    print(f"HTML: {html_path}")

    if write_png:
        png_path = OUTPUT_DIR / f"{stem}.png"
        try:
            fig.write_image(str(png_path), width=1400, height=1400, scale=2)
            print(f"PNG:  {png_path}")
        except Exception as e:
            print(f"PNG 저장 실패 (kaleido 설치 확인): {e}", file=sys.stderr)


def print_stats(rows: list[dict], mode: str) -> None:
    jobs = {r["job_id"] for r in rows}
    skills = {r["skill"] for r in rows}
    mids = {r.get("category" if mode == "category" else "company") for r in rows}
    print(f"  조회 행(REQUIRES): {len(rows)}")
    print(f"  공고(Job): {len(jobs)}")
    print(f"  스킬(Skill): {len(skills)}")
    print(f"  {'직군' if mode == 'category' else '기업'}: {len(mids)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="JobFit Neo4j Sunburst 시각화")
    parser.add_argument(
        "--mode",
        choices=["category", "company"],
        default="category",
        help="category: JobFit→직군→공고→스킬 / company: JobFit→기업→공고→스킬",
    )
    parser.add_argument("--png", action="store_true", help="PNG도 저장 (kaleido 필요, 느릴 수 있음)")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Neo4j 대신 data/processed/jobs_phase1.pkl 사용",
    )
    parser.add_argument(
        "--stem",
        default=None,
        help="출력 파일명 접두사 (기본: sunburst_{mode})",
    )
    args = parser.parse_args()

    rows = fetch_rows(args.mode, offline=args.offline)
    print_stats(rows, args.mode)

    df = build_sunburst_df(rows, args.mode)
    title_suffix = "직군" if args.mode == "category" else "기업"
    fig = make_figure(df, args.mode, title_suffix)

    stem = args.stem or f"sunburst_{args.mode}"
    save_outputs(fig, stem, args.png)
    print("완료. 브라우저에서 HTML을 열면 확대·호버 가능합니다.")


if __name__ == "__main__":
    main()
