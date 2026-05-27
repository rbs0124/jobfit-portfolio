"""
데이터셋 시각화 — jobs_phase1.pkl 기반
출력: data/processed/dataset_overview.png
"""

import pickle
import json
from pathlib import Path
from collections import Counter, defaultdict

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import seaborn as sns

PROCESSED = Path("data/processed")
OUT_PATH = PROCESSED / "dataset_overview.png"

# ── 데이터 로드 ──────────────────────────────────────────────────────────────
print("Loading pkl...")
with open(PROCESSED / "jobs_phase1.pkl", "rb") as f:
    df = pickle.load(f)

print(f"  {len(df):,} rows, columns: {list(df.columns)}")

# ── 집계 ────────────────────────────────────────────────────────────────────
cat_counts = df["category"].value_counts()

skill_col = "canonical_skills" if "canonical_skills" in df.columns else "skill_list"
all_skills = [s for lst in df[skill_col] for s in lst]
skill_freq = Counter(all_skills)
top30 = skill_freq.most_common(30)

skills_per_job = df[skill_col].apply(len)

# 스킬×직군 행렬 (각 직군에서의 등장 비율, 상위 25 스킬)
top25_skills = [s for s, _ in skill_freq.most_common(25)]
categories = cat_counts.index.tolist()

cat_skill_mat = defaultdict(lambda: defaultdict(int))
cat_totals = defaultdict(int)
for _, row in df.iterrows():
    cat = row["category"]
    cat_totals[cat] += 1
    for sk in row[skill_col]:
        if sk in top25_skills:
            cat_skill_mat[cat][sk] += 1

heat = np.zeros((len(categories), len(top25_skills)))
for i, cat in enumerate(categories):
    for j, sk in enumerate(top25_skills):
        heat[i, j] = cat_skill_mat[cat][sk] / max(cat_totals[cat], 1) * 100

# ── 레이아웃 ─────────────────────────────────────────────────────────────────
fig = plt.figure(figsize=(22, 18), facecolor="#0f1117")
fig.suptitle("JobFit Dataset Overview  ·  250,511 IT Job Postings  ·  112 Skills  ·  7 Categories",
             fontsize=16, color="white", y=0.98, fontweight="bold")

gs = fig.add_gridspec(3, 2, hspace=0.45, wspace=0.35,
                      left=0.07, right=0.97, top=0.93, bottom=0.05)

AX_STYLE = dict(facecolor="#1a1d27")
LABEL_COLOR = "#c8ccd8"
GRID_COLOR = "#2e3045"
ACCENT = "#5b8dee"

# ── 1. 직군 분포 ─────────────────────────────────────────────────────────────
ax1 = fig.add_subplot(gs[0, 0], **AX_STYLE)
colors_cat = sns.color_palette("husl", len(cat_counts))
bars = ax1.barh(cat_counts.index[::-1], cat_counts.values[::-1], color=colors_cat[::-1], height=0.6)
for bar, val in zip(bars, cat_counts.values[::-1]):
    pct = val / len(df) * 100
    ax1.text(bar.get_width() + 300, bar.get_y() + bar.get_height() / 2,
             f"{val:,}  ({pct:.1f}%)", va="center", fontsize=9, color=LABEL_COLOR)
ax1.set_title("Category Distribution", color="white", fontsize=12, pad=10)
ax1.set_xlabel("Job Count", color=LABEL_COLOR, fontsize=9)
ax1.tick_params(colors=LABEL_COLOR, labelsize=9)
ax1.spines[:].set_color(GRID_COLOR)
ax1.set_xlim(0, cat_counts.max() * 1.35)
ax1.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"{int(x):,}"))

# ── 2. 스킬당 잡 수 분포 ────────────────────────────────────────────────────
ax2 = fig.add_subplot(gs[0, 1], **AX_STYLE)
clipped = skills_per_job.clip(upper=20)
ax2.hist(clipped, bins=range(1, 22), color=ACCENT, edgecolor="#0f1117", linewidth=0.5, rwidth=0.85)
med = skills_per_job.median()
mean = skills_per_job.mean()
ax2.axvline(mean, color="#f0a500", lw=1.5, linestyle="--", label=f"Mean {mean:.1f}")
ax2.axvline(med, color="#e05c5c", lw=1.5, linestyle="--", label=f"Median {med:.0f}")
ax2.legend(facecolor="#1a1d27", labelcolor=LABEL_COLOR, fontsize=9, framealpha=0.8)
ax2.set_title("Skills per Job (capped at 20)", color="white", fontsize=12, pad=10)
ax2.set_xlabel("Skill Count", color=LABEL_COLOR, fontsize=9)
ax2.set_ylabel("Job Count", color=LABEL_COLOR, fontsize=9)
ax2.tick_params(colors=LABEL_COLOR, labelsize=9)
ax2.spines[:].set_color(GRID_COLOR)
ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"{int(x):,}"))

# ── 3. Top-30 스킬 빈도 ──────────────────────────────────────────────────────
ax3 = fig.add_subplot(gs[1, :], **AX_STYLE)
sk_names = [s for s, _ in top30][::-1]
sk_vals  = [v for _, v in top30][::-1]
pct_vals = [v / len(df) * 100 for v in sk_vals]
bar_colors = [sns.color_palette("Blues_r", len(top30))[i] for i in range(len(top30))]
bar_colors = bar_colors[::-1]
bars3 = ax3.barh(range(len(sk_names)), sk_vals, color=bar_colors, height=0.7)
for i, (val, pct) in enumerate(zip(sk_vals, pct_vals)):
    ax3.text(val + 200, i, f"{val:,}  ({pct:.1f}%)", va="center", fontsize=8, color=LABEL_COLOR)
ax3.set_yticks(range(len(sk_names)))
ax3.set_yticklabels(sk_names, fontsize=9, color=LABEL_COLOR)
ax3.set_title("Top 30 Skills by Frequency  (% = share of all jobs)", color="white", fontsize=12, pad=10)
ax3.set_xlabel("Appearances across jobs", color=LABEL_COLOR, fontsize=9)
ax3.tick_params(colors=LABEL_COLOR, labelsize=9)
ax3.spines[:].set_color(GRID_COLOR)
ax3.set_xlim(0, max(sk_vals) * 1.25)
ax3.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"{int(x):,}"))

# ── 4. 스킬×직군 히트맵 ─────────────────────────────────────────────────────
ax4 = fig.add_subplot(gs[2, :], **AX_STYLE)
sns.heatmap(
    heat,
    ax=ax4,
    xticklabels=top25_skills,
    yticklabels=categories,
    cmap="YlOrRd",
    annot=True,
    fmt=".0f",
    annot_kws={"size": 7},
    linewidths=0.3,
    linecolor="#0f1117",
    cbar_kws={"label": "% of jobs in category requiring skill"},
)
ax4.set_title("Skill × Category Heatmap  (% within category)", color="white", fontsize=12, pad=10)
ax4.tick_params(colors=LABEL_COLOR, labelsize=8, rotation=0)
ax4.set_xticklabels(ax4.get_xticklabels(), rotation=35, ha="right", color=LABEL_COLOR)
ax4.set_yticklabels(ax4.get_yticklabels(), color=LABEL_COLOR)
cbar = ax4.collections[0].colorbar
cbar.ax.tick_params(colors=LABEL_COLOR, labelsize=8)
cbar.ax.yaxis.label.set_color(LABEL_COLOR)

# ── 저장 ────────────────────────────────────────────────────────────────────
plt.savefig(OUT_PATH, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
print(f"Saved → {OUT_PATH}")
