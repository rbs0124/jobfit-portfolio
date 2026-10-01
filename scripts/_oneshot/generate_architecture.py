# -*- coding: utf-8 -*-
"""JobFit 시스템 아키텍처 — 겹침 없는 정밀 레이아웃"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from matplotlib import font_manager

font_manager.fontManager.addfont('C:/Windows/Fonts/malgun.ttf')
font_manager.fontManager.addfont('C:/Windows/Fonts/malgunbd.ttf')
plt.rcParams['font.family'] = 'Malgun Gothic'
plt.rcParams['axes.unicode_minus'] = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT  = os.path.join(ROOT, 'docs')
os.makedirs(OUT, exist_ok=True)

# ══════════════════════════════════════════════════════════════
# 캔버스
# ══════════════════════════════════════════════════════════════
FW, FH = 22, 17
BG     = '#FFFFFF'
SLATE  = '#F8FAFC'
BLUE_L = '#EFF6FF'
BLUE   = '#1E40AF'
DARK   = '#1E293B'
MID    = '#475569'
SUB    = '#94A3B8'
DIV    = '#CBD5E1'

fig = plt.figure(figsize=(FW, FH), facecolor=BG)
ax  = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, FW)
ax.set_ylim(0, FH)
ax.axis('off')

# ── 그리기 헬퍼 ───────────────────────────────────────────────
def panel(x, y, w, h, fc=SLATE, ec=MID, lw=1.6, r=0.22):
    """섹션 배경 패널"""
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f'round,pad=0,rounding_size={r}',
        facecolor=fc, edgecolor=ec, linewidth=lw, zorder=1))

def card(x, y, w, h, fc=BG, ec=DARK, lw=1.1, r=0.13):
    """내부 카드 박스"""
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f'round,pad=0,rounding_size={r}',
        facecolor=fc, edgecolor=ec, linewidth=lw, zorder=2))

def txt(x, y, s, sz=10, bold=False, col=DARK, ha='center', va='center'):
    ax.text(x, y, s, fontsize=sz,
            fontweight='bold' if bold else 'normal',
            color=col, ha=ha, va=va, zorder=3, linespacing=1.5)

def arrow(x1, y1, x2, y2, style='->', col=DIV, lw=1.3):
    ax.annotate('', xy=(x2, y2), xytext=(x1, y1), zorder=4,
                arrowprops=dict(arrowstyle=style, color=col, lw=lw))

# ── 섹션 레이블 (내부 상단, 박스와 절대 겹치지 않도록) ─────────
def label(x, y, w, h, text, col=MID):
    """섹션 제목: 패널 상단 왼쪽, 내부 카드와 겹치지 않는 위치에 배치"""
    tx = x + 0.28
    ty = y + h - 0.14   # 패널 내부 최상단
    ax.text(tx, ty, text,
            fontsize=9, fontweight='bold', color=col,
            va='top', ha='left', zorder=3)

# ══════════════════════════════════════════════════════════════
# 레이아웃 상수
# (섹션 y는 바닥 기준, 각 섹션 사이 화살표 공간 0.55 확보)
# ══════════════════════════════════════════════════════════════
MX = 0.4          # 좌우 여백
IH = 0.36         # 섹션 제목 영역 높이
IB = 0.22         # 섹션 하단 여백
IS = 0.22         # 섹션 좌우 여백

#         Y      H
EY, EH = 1.3,  2.4    # External
SY, SH = 4.2,  2.15   # Storage
BY, BH = 6.9,  2.65   # Backend
CY, CH = 10.1, 1.45   # Client
PY, PH = 12.1, 2.55   # Offline Pipeline

# 화살표 공간 확인
# External 상단: EY+EH = 3.7  /  Storage 하단: SY = 4.2  → 간격 0.5 OK
# Storage 상단: SY+SH = 6.35  /  Backend 하단: BY = 6.9  → 간격 0.55 OK
# Backend 상단: BY+BH = 9.55  /  Client 하단: CY = 10.1  → 간격 0.55 OK
# Client 상단: CY+CH = 11.55  /  Pipeline 하단: PY = 12.1 → 간격 0.55 OK

def card_y(sec_y, sec_h):
    """섹션 안 카드의 y 시작점 (제목 + 여백 아래)"""
    return sec_y + IB

def card_h(sec_h):
    """섹션 안 카드 높이"""
    return sec_h - IH - IB  # 상단 제목공간 + 하단 여백

# ══════════════════════════════════════════════════════════════
# 타이틀
# ══════════════════════════════════════════════════════════════
txt(FW/2, 16.4, 'JobFit — 시스템 아키텍처', sz=18, bold=True)
txt(FW/2, 15.9, 'Neo4j  ·  GraphSAGE  ·  Gemini RAG  ·  FastAPI  ·  React + Tailwind',
    sz=10.5, col=SUB)

# ══════════════════════════════════════════════════════════════
# 1. OFFLINE BUILD PIPELINE
# ══════════════════════════════════════════════════════════════
panel(MX, PY, FW-2*MX, PH, fc=BLUE_L, ec=BLUE)
label(MX, PY, FW-2*MX, PH, '오프라인 빌드 파이프라인', col=BLUE)

PIPE = [
    ('Kaggle CSV',        '원시 데이터'),
    ('1단계  전처리',     'spaCy · SBERT\nRegex 정규화'),
    ('2단계  그래프',     'Neo4j 적재\nCO_OCCURS'),
    ('3단계  GDS',        '가중 중심도\nLouvain'),
    ("2단계'  선행관계",  'Gemini 배치\n사이클 감지'),
    ('4단계  GNN',        'HeteroConv\nSAGEConv 128d'),
    ('모델 산출물',       'weights.pt\nembeddings.npy\nnode_id_map.pkl'),
]

n    = len(PIPE)
CW   = FW - 2*MX - 2*IS         # 사용 가능 너비
BW_P = CW / n - 0.08             # 카드 너비
BH_P = card_h(PH)                # 카드 높이
BY_P = card_y(PY, PH)            # 카드 y

for i, (title, sub) in enumerate(PIPE):
    cx = MX + IS + i * (BW_P + 0.08)
    card(cx, BY_P, BW_P, BH_P, fc=BG, ec=BLUE, lw=1.3)
    # 제목: 카드 세로 중심에서 약간 위
    txt(cx + BW_P/2, BY_P + BH_P * 0.63, title, sz=10.5, bold=True, col=BLUE)
    txt(cx + BW_P/2, BY_P + BH_P * 0.27, sub,   sz=9,   col=MID)
    if i < n - 1:
        arrow(cx + BW_P + 0.01, BY_P + BH_P/2,
              cx + BW_P + 0.07, BY_P + BH_P/2, col=BLUE)

# 오프라인 → Storage 메모 (경계 침범 없이 섹션 내 하단에 한 줄)
txt(FW/2, PY + 0.13,
    '2단계 → Neo4j 그래프 적재     4단계 → GNN 모델 저장',
    sz=8.5, col=BLUE, bold=False)

# ══════════════════════════════════════════════════════════════
# 2. CLIENT
# ══════════════════════════════════════════════════════════════
panel(MX, CY, FW-2*MX, CH, fc=SLATE, ec=MID)
label(MX, CY, FW-2*MX, CH, '클라이언트', col=MID)

cy_box = card_y(CY, CH)
ch_box = card_h(CH)
card(MX + IS, cy_box, FW-2*MX-2*IS, ch_box, fc=BG, ec=DARK, lw=1.2)
mid_y = cy_box + ch_box / 2
txt(FW/2, mid_y + 0.12, 'React + Tailwind CSS', sz=13, bold=True)
txt(FW/2, mid_y - 0.22,
    '공고 매칭  ·  갭 분석  ·  AI 로드맵  ·  시장 트렌드  ·  기업 분석  ·  경쟁자 비교  ·  추천 이유 (post-hoc 서브그래프)',
    sz=9.5, col=MID)

# Client ↔ Backend 화살표 (섹션 사이 여백에 배치)
arr_cx = FW / 2
arrow(arr_cx, CY, arr_cx, BY + BH, style='<->', col=MID, lw=1.3)
txt(arr_cx + 1.3, (CY + BY + BH) / 2, 'REST API / 폴링', sz=8.5, col=SUB)

# ══════════════════════════════════════════════════════════════
# 3. FASTAPI BACKEND
# ══════════════════════════════════════════════════════════════
panel(MX, BY, FW-2*MX, BH, fc=SLATE, ec=MID)
label(MX, BY, FW-2*MX, BH, '백엔드  —  FastAPI', col=MID)

API = [
    ('스킬 정규화',       'Regex 화이트리스트\n+ SBERT 코사인'),
    ('기능 1\n공고 매칭',  'Explore Top-50\n→ Jaccard Top-10'),
    ('기능 2\n갭 분석',    '중요도 ×\n카테고리 빈도'),
    ('기능 3\nAI 로드맵',  '위상정렬\n+ Gemini RAG'),
    ('기능 4\n시장 트렌드','가중 중심도\n+ 모멘텀'),
    ('기능 5\n기업 분석',  '버튼 진입\n재실행'),
    ('기능 6\n경쟁자 비교','사용자 DB 집계\n30명 미만 대체'),
    ('추천 이유\npost-hoc subgraph', 'Why 버튼\n자아 중심 그래프'),
]

na   = len(API)
AW   = (FW - 2*MX - 2*IS) / na - 0.1
AH   = card_h(BH)
AY   = card_y(BY, BH)
AGAP = 0.1

for i, (title, sub) in enumerate(API):
    ax_ = MX + IS + i * (AW + AGAP)
    card(ax_, AY, AW, AH, fc=BG, ec=DARK, lw=1.0, r=0.11)
    txt(ax_ + AW/2, AY + AH * 0.66, title, sz=10.5, bold=True)
    txt(ax_ + AW/2, AY + AH * 0.28, sub,   sz=8.5, col=MID)

# Backend ↔ Storage 화살표
for cx in [3.8, 11.0, 18.2]:
    arrow(cx, BY, cx, SY + SH, style='<->', col=DIV, lw=1.2)

# ══════════════════════════════════════════════════════════════
# 4. DATA & MODEL STORAGE
# ══════════════════════════════════════════════════════════════
panel(MX, SY, FW-2*MX, SH, fc=SLATE, ec=MID)
label(MX, SY, FW-2*MX, SH, '데이터 & 모델 저장소', col=MID)

SCY = card_y(SY, SH)
SCH = card_h(SH)

# 3개 카드 너비 수동 지정 (Neo4j가 넓음)
STORES = [
    (MX + IS,    7.4,  'Neo4j 5.20  +  GDS',
     '회사 · 공고 · 스킬 · 사용자\nCO_OCCURS · PREREQUISITE · REQUIRES · HAS_SKILL\nimportance_score · cluster_id · category_freq'),
    (MX + IS + 7.4 + 0.4, 5.3, 'GNN 모델',
     'weights.pt\nembeddings.npy  (N_jobs × 128d)\nnode_id_map.pkl'),
    (MX + IS + 7.4 + 0.4 + 5.3 + 0.4, 6.7, 'PostgreSQL 16',
     'users  (id · email · hashed_pw)\nJWT 인증 기반'),
]

for sx, sw, title, sub in STORES:
    card(sx, SCY, sw, SCH, fc=BG, ec=DARK, lw=1.2)
    txt(sx + sw/2, SCY + SCH * 0.67, title, sz=11, bold=True)
    txt(sx + sw/2, SCY + SCH * 0.3,  sub,   sz=9,  col=MID)

# Storage ↔ External 화살표
for cx in [3.8, 11.0, 18.2]:
    arrow(cx, SY, cx, EY + EH, style='<->', col=DIV, lw=1.2)

# ══════════════════════════════════════════════════════════════
# 5. EXTERNAL SERVICES
# ══════════════════════════════════════════════════════════════
panel(MX, EY, FW-2*MX, EH, fc=SLATE, ec=MID)
label(MX, EY, FW-2*MX, EH, '외부 서비스', col=MID)

ECY = card_y(EY, EH)
ECH = card_h(EH)

EXT = [
    ('Gemini API',
     '선행관계 배치 추출\n로드맵 설명 생성 (RAG)'),
    ('Sentence-BERT\nall-MiniLM-L6-v2',
     '스킬 임베딩 (384d)\n정규화 · 사용자 임베딩'),
    ('pytrends\n(Google Trends)',
     '일 1회 배치 캐싱\n모멘텀 점수 갱신\n스태일 캐시 폴백'),
    ('Kaggle  Job Dataset',
     '정적 CSV 원시 데이터\n기준일 UI 명시'),
]

ne   = len(EXT)
EW   = (FW - 2*MX - 2*IS) / ne - 0.15
EGAP = 0.15

for i, (title, sub) in enumerate(EXT):
    ex_ = MX + IS + i * (EW + EGAP)
    card(ex_, ECY, EW, ECH, fc=BG, ec=DARK, lw=1.0, r=0.13)
    txt(ex_ + EW/2, ECY + ECH * 0.66, title, sz=11, bold=True)
    txt(ex_ + EW/2, ECY + ECH * 0.3,  sub,   sz=9,  col=MID)

# ──────────────────────────────────────────────────────────────
out_path = os.path.join(OUT, 'system_architecture.png')
plt.savefig(out_path, dpi=160, bbox_inches='tight', facecolor=BG, pad_inches=0.3)
plt.close()
print(f'Saved: {out_path}')
