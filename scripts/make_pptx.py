"""
JobFit Presentation Generator
Generates JobFit_Presentation.pptx in the workspace root.
"""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Cm
import textwrap

# ── 색상 팔레트 ──────────────────────────────────────────────────────────────
DARK_BG    = RGBColor(0x0F, 0x10, 0x17)   # 거의 검정
CARD_BG    = RGBColor(0x1A, 0x1C, 0x27)   # 다크 카드
ACCENT     = RGBColor(0x6E, 0x5E, 0xF6)   # 보라 (primary)
ACCENT2    = RGBColor(0x2D, 0xD4, 0xBF)   # 청록
WHITE      = RGBColor(0xFF, 0xFF, 0xFF)
GRAY       = RGBColor(0xA0, 0xA0, 0xB0)
LIGHT      = RGBColor(0xE2, 0xE2, 0xF0)
SUCCESS    = RGBColor(0x4A, 0xDE, 0x80)
DANGER     = RGBColor(0xFB, 0x71, 0x85)
INFO_BG    = RGBColor(0x1E, 0x27, 0x48)
HEADER_BG  = RGBColor(0x6E, 0x5E, 0xF6)

W = Inches(13.33)   # 와이드 16:9
H = Inches(7.5)

prs = Presentation()
prs.slide_width  = W
prs.slide_height = H

BLANK = prs.slide_layouts[6]   # 완전 빈 레이아웃


# ── 헬퍼 함수 ────────────────────────────────────────────────────────────────

def add_rect(slide, x, y, w, h, fill=None, line=None, line_w=None):
    shape = slide.shapes.add_shape(1, x, y, w, h)
    shape.line.fill.background()
    if fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    else:
        shape.fill.background()
    if line:
        shape.line.color.rgb = line
        if line_w:
            shape.line.width = line_w
    else:
        if not fill:
            shape.line.fill.background()
        else:
            shape.line.fill.background()
    return shape


def add_text(slide, text, x, y, w, h,
             size=18, bold=False, color=WHITE, align=PP_ALIGN.LEFT,
             wrap=True, italic=False):
    txb = slide.shapes.add_textbox(x, y, w, h)
    tf  = txb.text_frame
    tf.word_wrap = wrap
    p   = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size   = Pt(size)
    run.font.bold   = bold
    run.font.italic = italic
    run.font.color.rgb = color
    return txb


def slide_bg(slide, color=DARK_BG):
    add_rect(slide, 0, 0, W, H, fill=color)


def eyebrow(slide, text, y=Inches(0.45)):
    add_text(slide, text.upper(), Inches(0.7), y, Inches(11.9), Inches(0.3),
             size=9, bold=True, color=ACCENT, align=PP_ALIGN.LEFT)


def title(slide, text, y=Inches(0.72)):
    add_text(slide, text, Inches(0.7), y, Inches(11.9), Inches(0.75),
             size=32, bold=True, color=WHITE)


def divider(slide, y=Inches(1.52)):
    add_rect(slide, Inches(0.7), y, Inches(11.93), Pt(1), fill=RGBColor(0x35, 0x35, 0x55))


def card(slide, x, y, w, h, accent=False):
    fill = RGBColor(0x26, 0x28, 0x40) if accent else CARD_BG
    shape = add_rect(slide, x, y, w, h, fill=fill)
    shape.line.color.rgb = RGBColor(0x35, 0x35, 0x55)
    shape.line.width = Pt(0.75)
    return shape


def body(slide, text, x, y, w, h=None, size=13, color=LIGHT, bold=False, align=PP_ALIGN.LEFT):
    h = h or Inches(0.32)
    add_text(slide, text, x, y, w, h, size=size, color=color, bold=bold, align=align)


def section_head(slide, text, x, y, w):
    add_text(slide, text, x, y, w, Inches(0.36), size=16, bold=True, color=WHITE)


def pill(slide, text, x, y, color=ACCENT, text_color=WHITE, width=None):
    w = width or (Inches(0.12) + Pt(len(text) * 7))
    add_rect(slide, x, y, w, Inches(0.26), fill=color)
    add_text(slide, text, x + Inches(0.05), y + Pt(3), w, Inches(0.26), size=10, color=text_color, align=PP_ALIGN.CENTER)
    return x + w + Inches(0.1)


def table_on_slide(slide, headers, rows, x, y, w, h_row=Inches(0.3)):
    col_w = w / len(headers)
    # header row
    for ci, hdr in enumerate(headers):
        cx = x + ci * col_w
        add_rect(slide, cx, y, col_w, h_row, fill=HEADER_BG)
        add_text(slide, hdr, cx + Inches(0.06), y + Pt(3), col_w - Inches(0.1), h_row,
                 size=11, bold=True, color=WHITE)
    # data rows
    for ri, row in enumerate(rows):
        ry = y + h_row + ri * h_row
        bg = RGBColor(0x1A, 0x1C, 0x27) if ri % 2 == 0 else RGBColor(0x22, 0x24, 0x38)
        for ci, cell in enumerate(row):
            cx = x + ci * col_w
            add_rect(slide, cx, ry, col_w, h_row, fill=bg)
            clr = SUCCESS if cell.startswith('✓') else (DANGER if cell.startswith('✗') else LIGHT)
            add_text(slide, cell, cx + Inches(0.06), ry + Pt(3), col_w - Inches(0.1), h_row,
                     size=10, color=clr)


def flow_step(slide, label, sub, x, y, w, arrow=True, color=ACCENT):
    card(slide, x, y, w, Inches(0.55))
    add_text(slide, label, x + Inches(0.1), y + Pt(4), w - Inches(0.2), Inches(0.3),
             size=12, bold=True, color=WHITE)
    add_text(slide, sub, x + Inches(0.1), y + Inches(0.3), w - Inches(0.2), Inches(0.22),
             size=9, color=GRAY)
    if arrow:
        add_text(slide, '▼', x + w / 2 - Inches(0.1), y + Inches(0.58), Inches(0.2), Inches(0.2),
                 size=10, color=ACCENT, align=PP_ALIGN.CENTER)


def callout(slide, text, x, y, w, tone='info'):
    bg = INFO_BG if tone == 'info' else RGBColor(0x1A, 0x2A, 0x1A)
    left_color = ACCENT2 if tone == 'info' else SUCCESS
    add_rect(slide, x, y, w, Inches(0.5), fill=bg)
    add_rect(slide, x, y, Inches(0.06), Inches(0.5), fill=left_color)
    add_text(slide, text, x + Inches(0.14), y + Pt(6), w - Inches(0.2), Inches(0.5),
             size=11, color=LIGHT, wrap=True)


# ─────────────────────────────────────────────────────────────────────────────
# Slide 0: Title
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
# accent bar
add_rect(s, 0, 0, Inches(0.18), H, fill=ACCENT)

add_text(s, 'TECH PRESENTATION', Inches(0.7), Inches(1.6), Inches(10), Inches(0.35),
         size=10, bold=True, color=ACCENT)
add_text(s, 'JobFit', Inches(0.7), Inches(2.05), Inches(10), Inches(1.2),
         size=64, bold=True, color=WHITE)
add_text(s, '그래프 신경망 기반 AI 커리어 플랫폼', Inches(0.7), Inches(3.35), Inches(10), Inches(0.5),
         size=22, color=GRAY)

divider(s, Inches(4.0))

# stats
for i, (val, lbl) in enumerate([('5단계', '데이터 파이프라인'), ('GNN + GDS', '핵심 알고리즘'), ('6가지', '핵심 기능')]):
    cx = Inches(0.7) + i * Inches(4.0)
    card(s, cx, Inches(4.3), Inches(3.7), Inches(1.1), accent=(i == 1))
    add_text(s, val, cx + Inches(0.15), Inches(4.38), Inches(3.4), Inches(0.55),
             size=26, bold=True, color=ACCENT if i == 1 else WHITE)
    add_text(s, lbl, cx + Inches(0.15), Inches(4.95), Inches(3.4), Inches(0.3),
             size=11, color=GRAY)

add_text(s, '파이프라인 · 핵심 알고리즘 · 값 도출 원리', Inches(0.7), Inches(5.6), Inches(11), Inches(0.3),
         size=11, color=RGBColor(0x60, 0x60, 0x80))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 1: 기존 vs JobFit
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Overview')
title(s, '기존 플랫폼 vs JobFit')
divider(s)

table_on_slide(s,
    ['항목', '기존 채용 플랫폼', 'JobFit'],
    [
        ['매칭 방식',   '키워드 일치 수',        'GNN 임베딩 코사인 유사도'],
        ['추천 근거',   '표시 없음',             'CO_OCCURS 서브그래프 시각화'],
        ['부족 스킬',   '없음',                  'Gap 분석 (우선순위 점수화)'],
        ['학습 순서',   '없음',                  'PREREQUISITE 위상 정렬 + AI 설명'],
        ['트렌드 분석', '없음',                  'GDS Weighted Degree + pytrends'],
        ['경쟁자 비교', '없음',                  '동일 직군 User DB 집계 / 시장 평균'],
    ],
    Inches(0.7), Inches(1.7), Inches(11.93)
)
callout(s, '핵심 차별점: 스킬을 독립 태그가 아닌 관계 구조(그래프)로 다룬다',
        Inches(0.7), Inches(5.8), Inches(11.93), 'info')


# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# Slide 2 (구 Slide 3): Phase 1 스킬 정규화 + SBERT
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Phase 1')
title(s, '스킬 전처리 & Sentence-BERT 정규화')
divider(s)

# ── 왼쪽: 문제 정의 + 4단계 파이프라인 ──
lx = Inches(0.7)
section_head(s, '문제 — 같은 스킬이 다르게 표기됨', lx, Inches(1.75), Inches(5.7))
card(s, lx, Inches(2.08), Inches(5.7), Inches(0.68))
body(s, '전부 같은 스킬:', lx + Inches(0.12), Inches(2.13), Inches(1.1), size=10, color=GRAY)
px = lx + Inches(1.25)
for t_pill in ['"리액트"', '"react.js"', '"ReactJS"', '"React 18"']:
    px = pill(s, t_pill, px, Inches(2.23), color=RGBColor(0x78, 0x4A, 0x00),
              text_color=RGBColor(0xFF, 0xD0, 0x60), width=Inches(1.05))

section_head(s, '4단계 처리 우선순위', lx, Inches(2.9), Inches(5.7))

# ① 규칙 기반 (2단계 상세)
card(s, lx, Inches(3.26), Inches(5.7), Inches(1.5))
body(s, '① 규칙 기반 처리 — 가장 먼저, O(1) 속도',
     lx + Inches(0.15), Inches(3.32), Inches(5.4), size=11, bold=True, color=ACCENT)
for li, (tag, desc) in enumerate([
    ('Alias 사전',    '"리액트"→React  /  "js"→JavaScript  /  "파이썬"→Python'),
    ('Regex 40+ 패턴', 'Java≠JavaScript 오탐 방지  /  C++·C#·R 특수문자 정확 처리'),
    ('Fuzzy 매칭',    '바이그램 유사도 ≥ 0.72 → 오타·공백 차이 흡수'),
]):
    body(s, f'· {tag}',
         lx + Inches(0.15), Inches(3.62) + li * Inches(0.3), Inches(1.45), size=10, bold=True, color=ACCENT2)
    body(s, desc,
         lx + Inches(1.65), Inches(3.62) + li * Inches(0.3), Inches(3.85), size=10, color=LIGHT)

# ② SBERT
flow_step(s, '② SBERT 코사인 유사도', '규칙으로 못 잡은 스킬 → cos ≥ 0.85 이면 동일 스킬로 병합',
          lx, Inches(4.86), Inches(5.7))
# ③ Gemini
flow_step(s, '③ Gemini LLM fallback', 'SBERT도 임계값 미달 시 → LLM이 canonical 이름 결정',
          lx, Inches(5.55), Inches(5.7), arrow=False)

# ── 오른쪽: SBERT 원리 상세 ──
rx = Inches(6.75)
section_head(s, 'Sentence-BERT(SBERT) 원리', rx, Inches(1.75), Inches(6.0))

card(s, rx, Inches(2.1), Inches(6.0), Inches(1.55))
body(s, '모델: all-MiniLM-L6-v2  |  출력: 384차원 벡터', rx + Inches(0.15), Inches(2.17), Inches(5.8), size=11, color=LIGHT)
body(s, '스킬명 문자열을 의미(Semantic) 공간의 벡터로 변환', rx + Inches(0.15), Inches(2.48), Inches(5.8), size=11, color=LIGHT)
body(s, '학습 방법: Siamese 네트워크로 NLI + STS 데이터셋 Fine-tuning', rx + Inches(0.15), Inches(2.79), Inches(5.8), size=11, color=GRAY)
body(s, '→ 의미가 비슷하면 벡터 방향이 가까워짐', rx + Inches(0.15), Inches(3.1), Inches(5.8), size=11, color=ACCENT2)
body(s, '→ TF-IDF(문자 빈도)와 달리 동의어·오타도 유사하게 처리', rx + Inches(0.15), Inches(3.38), Inches(5.8), size=11, color=ACCENT2)

card(s, rx, Inches(3.75), Inches(6.0), Inches(1.3), accent=True)
section_head(s, '유사도 계산 예시', rx + Inches(0.15), Inches(3.82), Inches(5.8))
for li, (a, b, score, clr) in enumerate([
    ('"React"',        '"리액트"',   'cos = 0.94  →  병합 ✓', SUCCESS),
    ('"Kubernetes"',   '"k8s"',      'cos = 0.91  →  병합 ✓', SUCCESS),
    ('"Python"',       '"Java"',     'cos = 0.31  →  별개 유지', DANGER),
]):
    body(s, f'{a}  vs  {b}', rx + Inches(0.15), Inches(4.2) + li * Inches(0.28), Inches(3.2), size=10, color=LIGHT)
    body(s, score, rx + Inches(3.4), Inches(4.2) + li * Inches(0.28), Inches(2.5), size=10, color=clr)

callout(s, '코사인 유사도 = (A·B)/(|A|×|B|)  — 문자열이 달라도 의미 공간에서 가까우면 같은 스킬로 판정',
        Inches(0.7), Inches(5.78), Inches(11.93))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 4: Phase 2 그래프 & CO_OCCURS
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Phase 2')
title(s, '그래프 구축 & CO_OCCURS')
divider(s)

# left
lx = Inches(0.7)
section_head(s, 'Neo4j 그래프 구조', lx, Inches(1.75), Inches(5.7))
card(s, lx, Inches(2.15), Inches(5.7), Inches(1.1))
body(s, 'Company → HIRES → Job → REQUIRES → Skill', lx + Inches(0.15), Inches(2.25), Inches(5.4), size=12, color=ACCENT2)
body(s, 'Skill → CO_OCCURS {count} → Skill', lx + Inches(0.15), Inches(2.62), Inches(5.4), size=12, color=RGBColor(0xFF, 0xD0, 0x60))
body(s, 'Skill → PREREQUISITE → Skill', lx + Inches(0.15), Inches(2.99), Inches(5.4), size=12, color=LIGHT)

table_on_slide(s,
    ['관계', '수량', '생성 방식'],
    [
        ['REQUIRES',    '15,000개', '시딩 직접 적재'],
        ['CO_OCCURS',   '1,613개',  '알고리즘 계산'],
        ['HIRES',       '5,000개',  '시딩 직접 적재'],
        ['PREREQUISITE','13개+',    '도메인 정의'],
    ],
    lx, Inches(3.4), Inches(5.7), h_row=Inches(0.3)
)

# right
rx = Inches(6.8)
section_head(s, 'CO_OCCURS 생성 알고리즘', rx, Inches(1.75), Inches(5.8))
card(s, rx, Inches(2.15), Inches(5.8), Inches(3.0), accent=True)
code_lines = [
    '# 공고별 스킬 쌍 카운트',
    'for 공고 j:',
    '    skills = j의 REQUIRES 스킬들',
    '    for (A, B) in combinations(skills, 2):',
    '        pair_count[(A,B)] += 1',
    '',
    '공고A: [Python, SQL, Django]',
    '공고B: [Python, FastAPI, Docker]',
    '→ (Python, SQL): 2번',
    '→ Neo4j에 count로 저장',
]
for li, ln in enumerate(code_lines):
    clr = ACCENT2 if ln.startswith('#') else (RGBColor(0xFF, 0xD0, 0x60) if ln.startswith('→') else LIGHT)
    body(s, ln, rx + Inches(0.15), Inches(2.25) + li * Inches(0.28), Inches(5.5), size=10, color=clr)

callout(s, 'CO_OCCURS = 채용 시장이 실제로 함께 요구하는 스킬 조합. 단순 태그 유사도가 아닌 귀납적 시장 신호',
        Inches(0.7), Inches(5.8), Inches(11.93))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 5: Phase 3 GDS
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Phase 3')
title(s, 'GDS 알고리즘')
divider(s)

for col, (head, sub, items) in enumerate([
    ('Weighted Degree → importance_score',
     'CO_OCCURS 그래프를 무향(UNDIRECTED) + 가중치로 투영',
     [
         ('accent', 'WD(Python) = Σ CO_OCCURS.count = 3,240'),
         ('accent', 'WD(HTML)   = Σ CO_OCCURS.count = 890'),
         ('gray',   '많은 스킬과 강하게 연결 = 시장 핵심 스킬'),
         ('', ''),
         ('head',   'PageRank 대신 WD인 이유'),
         ('normal', 'PageRank: 방향성 전파 가정 → 웹 링크에 적합'),
         ('normal', 'CO_OCCURS: 무향+빈도 구조 → WD가 더 적합'),
     ]),
    ('Louvain → cluster_id',
     '모듈성(Modularity) Q 최대화로 스킬 군집 자동 발견',
     [
         ('accent', '클러스터 0: Python · Django · FastAPI'),
         ('accent2','클러스터 1: React · TypeScript · Next.js'),
         ('normal', '클러스터 2: Docker · K8s · AWS'),
         ('', ''),
         ('head',   '활용처'),
         ('normal', 'GNN 입력 피처 (Company 노드 차원)'),
         ('normal', '트렌드 화면 스킬 군집 시각화'),
     ]),
]):
    cx = Inches(0.7) + col * Inches(6.15)
    section_head(s, head, cx, Inches(1.75), Inches(5.9))
    body(s, sub, cx, Inches(2.15), Inches(5.9), size=10, color=GRAY)
    card(s, cx, Inches(2.45), Inches(5.9), Inches(3.0), accent=(col == 0))
    for li, (tone, txt) in enumerate(items):
        if not txt:
            continue
        clr = (ACCENT if tone == 'accent' else
               ACCENT2 if tone == 'accent2' else
               WHITE if tone == 'head' else LIGHT)
        sz  = 13 if tone == 'head' else 11
        bold= tone == 'head'
        body(s, txt, cx + Inches(0.15), Inches(2.55) + li * Inches(0.38),
             Inches(5.6), size=sz, color=clr, bold=bold)


# ─────────────────────────────────────────────────────────────────────────────
# Slide 6: Phase 4 GNN
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Phase 4')
title(s, 'GNN — Heterogeneous GraphSAGE')
divider(s)

# left
lx = Inches(0.7)
section_head(s, '모델 아키텍처', lx, Inches(1.75), Inches(5.7))
table_on_slide(s,
    ['노드', '피처', '차원'],
    [
        ['Skill',   'Sentence-Transformer 임베딩', '384'],
        ['Job',     '직군 원-핫 + 급여 구간', '128'],
        ['Company', '원-핫 + cluster_id', '25+K'],
    ],
    lx, Inches(2.1), Inches(5.7), h_row=Inches(0.3)
)
card(s, lx, Inches(3.2), Inches(5.7), Inches(2.3), accent=True)
for li, ln in enumerate([
    'Linear 투영 → hidden=256',
    'HeteroConv Layer 1 (SAGEConv, 256)',
    '  job→skill / skill→job / company→job',
    'HeteroConv Layer 2 (SAGEConv, 128)',
    '출력: 128차원 임베딩',
    '  job_embeddings.npy / skill_embeddings.npy',
]):
    clr = ACCENT2 if ln.startswith('출력') else (GRAY if ln.startswith('  ') else LIGHT)
    body(s, ln, lx + Inches(0.15), Inches(3.3) + li * Inches(0.35), Inches(5.4), size=11, color=clr)

# ── 오른쪽: GNN 학습 단계별 설명 ──
rx = Inches(6.8)
section_head(s, 'GNN 학습 — 5단계로 쉽게', rx, Inches(1.75), Inches(5.8))

steps_gnn = [
    ('STEP 1  그래프 만들기',
     'Job 노드 + Skill 노드를 REQUIRES 엣지로 연결. "이 공고는 이 스킬이 필요하다"는 관계가 엣지'),
    ('STEP 2  이웃 집계 (GraphSAGE 핵심)',
     '"백엔드 공고"의 임베딩 = 이웃 스킬(Python, SQL, Django) 벡터를 MEAN으로 집계 후 자신의 피처와 합산'),
    ('STEP 3  정답/오답 쌍 생성',
     'Positive: 실제로 존재하는 (공고-스킬) 쌍  |  Negative: 랜덤으로 뽑은 없는 쌍'),
    ('STEP 4  Loss 계산 & 역전파',
     'BCE Loss = σ(Job벡터 · Skill벡터)가 Positive면 1에 가깝게, Negative면 0에 가깝게 학습'),
    ('STEP 5  임베딩 추출 & 저장',
     '학습 완료 후 모든 Job/Skill 노드의 128차원 벡터를 .npy 파일로 저장 → 서빙에 재사용'),
]
for i, (st_title, st_body) in enumerate(steps_gnn):
    accent = i in (1, 3)
    card(s, rx, Inches(2.1) + i * Inches(0.82), Inches(5.8), Inches(0.72), accent=accent)
    body(s, st_title, rx + Inches(0.12), Inches(2.17) + i * Inches(0.82),
         Inches(5.6), size=11, bold=True, color=ACCENT if accent else WHITE)
    add_text(s, st_body, rx + Inches(0.12), Inches(2.42) + i * Inches(0.82),
             Inches(5.6), Inches(0.38), size=10, color=GRAY, wrap=True)

callout(s, 'Inductive 학습: STEP 2의 "이웃 집계" 덕분에 신규 공고도 스킬 벡터 평균으로 즉시 임베딩 생성 — 재학습 불필요',
        Inches(0.7), Inches(6.25), Inches(11.93))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 7: Serving 추천 파이프라인
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Serving')
title(s, '추천 파이프라인 — 2단계')
divider(s)

# 왼쪽: 전체 흐름 + Cold Start
lx = Inches(0.7)
section_head(s, '전체 흐름', lx, Inches(1.75), Inches(5.7))
for i, (lbl, sub, arrow) in enumerate([
    ('① 스킬 정규화',    '입력 스킬 → 표준명 변환', True),
    ('② GNN Explore',   '스킬 임베딩 평균 → 사용자 벡터 (128차원)', True),
    ('③ 코사인 유사도',  'vs 5,000개 공고 임베딩 → Top-50 후보', True),
    ('④ Jaccard 재랭킹', '|user∩job|/|user∪job| → Top-10 최종', True),
    ('결과 반환',        '공고 목록 + 매칭률 + 스킬 정보', False),
]):
    flow_step(s, lbl, sub, lx, Inches(2.15) + i * Inches(0.72), Inches(5.7), arrow=arrow)

# Cold Start 설명 박스
card(s, lx, Inches(5.8), Inches(5.7), Inches(0.95))
body(s, 'Cold Start (스킬 4개 이하)', lx + Inches(0.15), Inches(5.87), Inches(5.4),
     size=11, bold=True, color=ACCENT2)
body(s, '스킬이 적으면 GNN 임베딩 평균이 노이즈에 가까워짐',
     lx + Inches(0.15), Inches(6.18), Inches(5.4), size=10, color=GRAY)
body(s, '→ Neo4j에서 스킬 교집합 수 직접 카운트로 대체 (신규 유저 안전장치)',
     lx + Inches(0.15), Inches(6.48), Inches(5.4), size=10, color=LIGHT)

# 오른쪽: 왜 두 단계인가 (카드 높이 충분히 확보)
rx = Inches(6.8)
section_head(s, '왜 두 단계인가', rx, Inches(1.75), Inches(5.8))
for bx_y, bx_h, bx_title, items in [
    (Inches(2.1), Inches(1.15), 'GNN만 쓰면', [
        (SUCCESS, '✓ 의미적으로 유사한 공고 탐색 가능'),
        (DANGER,  '✗ 실제 스킬 일치를 보장하지 않음'),
        (DANGER,  '✗ 추천 근거 설명이 어려움'),
    ]),
    (Inches(3.35), Inches(1.15), 'Jaccard만 쓰면', [
        (SUCCESS, '✓ 실제 스킬 일치율 높음, 해석 쉬움'),
        (DANGER,  '✗ 탐색 범위 좁음 (완전 일치에만 의존)'),
        (DANGER,  '✗ 동의어 스킬 매칭 불가'),
    ]),
    (Inches(4.6), Inches(1.15), 'GNN(Top-50) → Jaccard(Top-10)', [
        (ACCENT2, '● GNN: 의미 공간 넓게 탐색 (Recall 확보)'),
        (ACCENT2, '● Jaccard: 실용 기준 정밀 선별 (Precision 확보)'),
        (GRAY,    '  커버리지 + 정확도 동시 확보'),
    ]),
]:
    is_accent = '→' in bx_title
    card(s, rx, bx_y, Inches(5.8), bx_h, accent=is_accent)
    section_head(s, bx_title, rx + Inches(0.15), bx_y + Pt(6), Inches(5.5))
    for li, (clr, txt) in enumerate(items):
        body(s, txt, rx + Inches(0.15), bx_y + Inches(0.42) + li * Inches(0.3),
             Inches(5.5), size=11, color=clr)


# ─────────────────────────────────────────────────────────────────────────────
# Slide 8: 핵심 기능 요약
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Features')
title(s, '핵심 기능 — 값 도출 원리')
divider(s)

features = [
    ('Gap 분석', [
        'priority = importance_score × cf_[직군]',
        'importance: GDS Weighted Degree',
        'cf_[직군]: 직군 공고 출현 빈도',
        '시장 핵심 + 직군 요구 스킬이 1순위',
    ]),
    ('AI 로드맵', [
        'Gap 스킬 → PREREQUISITE 서브그래프',
        'NetworkX DAG topological_sort()',
        'Gemini 코멘트 (15s timeout + fallback)',
        '단순 중요도 정렬이 아닌 의존성 순서',
    ]),
    ('시장 트렌드', [
        'WD: 그래프 구조적 중심성',
        'cf_*: 직군 특화 출현 빈도',
        'momentum: Google 검색 트렌드',
        '매일 03:00 APScheduler 자동 갱신',
    ]),
    ('추천 근거 XAI', [
        'vis-network 인터랙티브 그래프',
        '청록=내스킬 / 분홍=Gap / 회색=연관',
        'REQUIRES 실선 + CO_OCCURS 점선',
        '"왜 이 공고?" 그래프로 직접 설명',
    ]),
    ('경쟁자 비교', [
        '동일직군 ≥5명 → DB 집계',
        '미달 시 → 공고 기반 시장평균 대체',
        'strengths / weaknesses / unique 분류',
        '레이더·영역·막대 4종 차트',
    ]),
    ('기업 분석', [
        '기업명 검색 → 요구 스킬 집계',
        '커버리지 % + missing_skills 우선순위',
        '직군 필터 + 기업 맞춤 Gap 로드맵',
        '로드맵 생성 모듈 재사용',
    ]),
]

col_w = Inches(3.84)
for i, (head, lines) in enumerate(features):
    col = i % 3
    row = i // 3
    cx = Inches(0.7) + col * (col_w + Inches(0.06))
    cy = Inches(1.75) + row * Inches(2.4)
    card(s, cx, cy, col_w, Inches(2.25))
    section_head(s, head, cx + Inches(0.15), cy + Pt(8), col_w - Inches(0.3))
    for li, ln in enumerate(lines):
        body(s, ln, cx + Inches(0.15), cy + Inches(0.45) + li * Inches(0.38),
             col_w - Inches(0.3), size=11)


# ─────────────────────────────────────────────────────────────────────────────
# Slide 9: Feature 1 — 공고 매칭 + XAI
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Feature 1')
title(s, '공고 매칭 + 추천 근거 (XAI)')
divider(s)

lx = Inches(0.7)
section_head(s, '공고 매칭', lx, Inches(1.75), Inches(5.7))

# GNN 모드
card(s, lx, Inches(2.12), Inches(5.7), Inches(1.2), accent=True)
body(s, '스킬 5개 이상 — GNN 모드', lx + Inches(0.15), Inches(2.2), Inches(5.4), size=10, bold=True, color=ACCENT)
body(s, '① 보유 스킬 임베딩 평균 → 사용자 벡터 (128차원)', lx + Inches(0.15), Inches(2.48), Inches(5.4), size=11)
body(s, '② 전체 공고와 코사인 유사도 → Top-50 후보', lx + Inches(0.15), Inches(2.78), Inches(5.4), size=11)
body(s, '③ Jaccard 재랭킹 → Top-10 최종 반환', lx + Inches(0.15), Inches(3.08), Inches(5.4), size=11)

# Cold Start 박스 (충분한 높이)
card(s, lx, Inches(3.42), Inches(5.7), Inches(1.1))
body(s, '스킬 4개 이하 — Cold Start (신규 유저 안전장치)', lx + Inches(0.15), Inches(3.49), Inches(5.4),
     size=10, bold=True, color=ACCENT2)
body(s, '문제: 스킬 적으면 임베딩 평균이 노이즈에 가까워짐 → GNN 결과 신뢰 불가',
     lx + Inches(0.15), Inches(3.76), Inches(5.4), size=10, color=GRAY)
body(s, '해결: Neo4j에서 스킬 교집합 수를 직접 카운트해 공고 정렬 (임베딩 연산 없이 즉시 반환)',
     lx + Inches(0.15), Inches(4.05), Inches(5.4), size=10, color=LIGHT)

# 반환 정보 — 텍스트 겹치지 않도록 충분한 높이와 간격
card(s, lx, Inches(4.62), Inches(5.7), Inches(0.75))
body(s, '반환 정보', lx + Inches(0.15), Inches(4.68), Inches(5.4), size=11, bold=True, color=WHITE)
# 태그를 두 줄로 나눠서 겹침 방지
tags1 = ['공고 제목', '회사명', '직군']
tags2 = ['매칭률 (%)', '일치 스킬 수', 'GNN 유사도']
px = lx + Inches(0.15)
for t_text in tags1:
    px = pill(s, t_text, px, Inches(4.93), color=RGBColor(0x35, 0x35, 0x65), width=Inches(1.25))
px = lx + Inches(0.15)
for t_text in tags2:
    px = pill(s, t_text, px, Inches(5.22), color=RGBColor(0x35, 0x35, 0x65), width=Inches(1.45))

rx = Inches(6.8)
section_head(s, '추천 근거 시각화 (XAI)', rx, Inches(1.75), Inches(5.8))
card(s, rx, Inches(2.12), Inches(5.8), Inches(2.0))
body(s, 'vis-network 인터랙티브 그래프', rx + Inches(0.15), Inches(2.2), Inches(5.5), size=10, color=GRAY)
legend = [
    ('■', ACCENT,                            '사각형 — 공고 노드 (중심)'),
    ('●', ACCENT2,                           '청록 — 내가 보유한 스킬'),
    ('●', RGBColor(0xFB, 0x71, 0x85),        '분홍 — 내게 없는 스킬 (Gap)'),
    ('●', RGBColor(0x71, 0x71, 0x7A),        '회색 — CO_OCCURS 연관 스킬'),
]
for li, (sym, clr, txt) in enumerate(legend):
    body(s, sym, rx + Inches(0.15), Inches(2.5) + li * Inches(0.36), Inches(0.2), size=14, color=clr)
    body(s, txt, rx + Inches(0.4), Inches(2.5) + li * Inches(0.36), Inches(5.2), size=11)

card(s, rx, Inches(4.22), Inches(5.8), Inches(0.65))
body(s, '보라 실선: REQUIRES (공고→스킬)  |  점선: CO_OCCURS (스킬↔스킬)', rx + Inches(0.15), Inches(4.32), Inches(5.5), size=11)
body(s, 'GNN 유사도 + Jaccard 비율 함께 표시', rx + Inches(0.15), Inches(4.64), Inches(5.5), size=11, color=GRAY)

callout(s, '"왜 이 공고가 추천됐는가"를 그래프 구조로 직접 설명 — 설명 가능한 AI(XAI)',
        Inches(0.7), Inches(5.8), Inches(11.93))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 10: Feature 2 — Gap 분석
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Feature 2')
title(s, 'Gap 분석')
divider(s)

lx = Inches(0.7)
section_head(s, '목적', lx, Inches(1.75), Inches(5.7))
body(s, '특정 공고에 지원하기 위해 무엇을 더 배워야 하는지 우선순위화', lx, Inches(2.1), Inches(5.7), size=12, color=GRAY)
card(s, lx, Inches(2.5), Inches(5.7), Inches(0.9))
section_head(s, '계산 방식', lx + Inches(0.15), Inches(2.57), Inches(5.4))
body(s, 'missing  = job_skills − user_skills', lx + Inches(0.15), Inches(2.93), Inches(5.4), size=12, color=ACCENT2)
body(s, 'priority = importance_score × cf_[직군]', lx + Inches(0.15), Inches(3.25), Inches(5.4), size=12, color=ACCENT2)

card(s, lx, Inches(3.6), Inches(5.7), Inches(1.4), accent=True)
section_head(s, '우선순위 예시 (백엔드)', lx + Inches(0.15), Inches(3.68), Inches(5.4))
table_on_slide(s,
    ['스킬', 'importance', 'cf_Backend', 'priority'],
    [['Django','3,100','0.82','2,542'],['Docker','2,800','0.75','2,100'],['AWS','2,600','0.60','1,560']],
    lx + Inches(0.1), Inches(4.06), Inches(5.5), h_row=Inches(0.27)
)

rx = Inches(6.8)
section_head(s, '두 지표의 의미', rx, Inches(1.75), Inches(5.8))
for b_y, b_head, b_lines in [
    (Inches(2.1), 'importance_score', [
        'GDS Weighted Degree 결과값',
        'CO_OCCURS 그래프에서 다른 스킬과 연결 강도 합산',
        '→ 전체 시장에서 얼마나 중심적인 스킬인가',
    ]),
    (Inches(3.4), 'cf_[직군]', [
        '해당 직군 공고에서의 출현 빈도 (0~1 정규화)',
        'Skill 노드에 cf_Backend, cf_Frontend ... 속성으로 저장',
        '→ 이 직군에서 특히 많이 요구되는가',
    ]),
]:
    card(s, rx, b_y, Inches(5.8), Inches(1.1))
    section_head(s, b_head, rx + Inches(0.15), b_y + Pt(6), Inches(5.5))
    for li, ln in enumerate(b_lines):
        clr = ACCENT2 if ln.startswith('→') else LIGHT
        body(s, ln, rx + Inches(0.15), b_y + Inches(0.38) + li * Inches(0.28), Inches(5.5), size=11, color=clr)

callout(s, '두 지표의 곱: 시장 전체에서 핵심이고 + 이 직군에서도 자주 나오는 스킬이 최우선',
        Inches(0.7), Inches(5.8), Inches(11.93))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 11: Feature 3 — AI 커리어 로드맵
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Feature 3')
title(s, 'AI 커리어 로드맵')
divider(s)

lx = Inches(0.7)
section_head(s, '처리 흐름 (비동기)', lx, Inches(1.75), Inches(5.7))
steps = [
    ('POST /roadmap/start', 'task_id 즉시 반환'),
    ('① Gap 스킬 추출', '미보유 + 중요도 상위 20개'),
    ('② PREREQUISITE 서브그래프', 'Gap 스킬 간 선행 관계 조회'),
    ('③ NetworkX 위상 정렬', 'DAG topological_sort()'),
    ('④ Gemini 학습 코멘트', '선행 관계 반영 AI 설명 (15s timeout)'),
    ('GET /roadmap/status 폴링', '1.5초마다 → done/error 확인'),
]
for i, (lbl, sub) in enumerate(steps):
    flow_step(s, lbl, sub, lx, Inches(2.1) + i * Inches(0.73), Inches(5.7), arrow=(i < 5))

rx = Inches(6.8)
section_head(s, '왜 위상 정렬인가', rx, Inches(1.75), Inches(5.8))
card(s, rx, Inches(2.1), Inches(5.8), Inches(0.95))
section_head(s, '단순 중요도 정렬의 문제', rx + Inches(0.15), Inches(2.17), Inches(5.5))
body(s, 'Docker(2,800점) → Python(3,240점) 순으로 정렬', rx + Inches(0.15), Inches(2.55), Inches(5.5), size=11)
body(s, '→ Python 모르는데 Django부터 배우는 상황 발생', rx + Inches(0.15), Inches(2.85), Inches(5.5), size=11, color=DANGER)

card(s, rx, Inches(3.2), Inches(5.8), Inches(1.5), accent=True)
section_head(s, '위상 정렬 예시', rx + Inches(0.15), Inches(3.27), Inches(5.5))
body(s, 'PREREQUISITE: Python→Django, FastAPI  /  SQL→SQLAlchemy', rx + Inches(0.15), Inches(3.65), Inches(5.5), size=11, color=GRAY)
body(s, '정렬: Python → SQL → FastAPI → Django → SQLAlchemy', rx + Inches(0.15), Inches(3.97), Inches(5.5), size=12, color=ACCENT2)

card(s, rx, Inches(4.8), Inches(5.8), Inches(0.88))
section_head(s, 'Gemini 코멘트 포함 내용', rx + Inches(0.15), Inches(4.87), Inches(5.5))
body(s, '① 순서 요약  ② 선행 건너뛰면 생기는 병목  ③ 상위 3개 학습법  ④ 보유 스킬 연결점',
     rx + Inches(0.15), Inches(5.25), Inches(5.5), size=11)


# ─────────────────────────────────────────────────────────────────────────────
# Slide 12: Feature 4+5 — 시장 트렌드 & 경쟁자 비교
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Feature 4 + 5')
title(s, '시장 트렌드 & 경쟁자 비교')
divider(s)

lx = Inches(0.7)
section_head(s, '시장 트렌드 — 3가지 신호', lx, Inches(1.75), Inches(5.7))
table_on_slide(s,
    ['신호', '출처', '의미'],
    [
        ['importance_score', 'GDS Weighted Degree', '그래프 구조적 중심성'],
        ['cf_[직군]',         '공고 출현 빈도',       '직군 특화도'],
        ['momentum_score',   'pytrends (Google)',    '검색 상승 트렌드'],
    ],
    lx, Inches(2.1), Inches(5.7), h_row=Inches(0.32)
)
# 3개 탭 구성 (카드 높이 충분히)
card(s, lx, Inches(3.12), Inches(5.7), Inches(1.3))
section_head(s, '3개 탭 구성', lx + Inches(0.15), Inches(3.19), Inches(5.4))
for li, ln in enumerate([
    'Top Skills: importance × cf 가중치 막대 차트',
    'Rising Skills: momentum_score 상위 (신흥 스킬)',
    'Clusters: Louvain 군집별 대표 스킬 목록',
    '매일 03:00 APScheduler → momentum_score 자동 갱신',
]):
    clr = GRAY if li == 3 else LIGHT
    body(s, ln, lx + Inches(0.15), Inches(3.56) + li * Inches(0.28), Inches(5.4), size=11, color=clr)

rx = Inches(6.8)
section_head(s, '경쟁자 비교', rx, Inches(1.75), Inches(5.8))

# 데이터 소스 결정 로직 (충분한 높이)
card(s, rx, Inches(2.1), Inches(5.8), Inches(1.05))
section_head(s, '데이터 소스 결정 로직', rx + Inches(0.15), Inches(2.17), Inches(5.5))
body(s, '동일 직군 User ≥ 5명 → User DB 집계 (실제 지원자 스킬 빈도)', rx + Inches(0.15), Inches(2.53), Inches(5.5), size=11)
body(s, '동일 직군 User < 5명 → 공고 기반 시장 평균 (cf_[직군]) 대체', rx + Inches(0.15), Inches(2.83), Inches(5.5), size=11, color=GRAY)

# 반환 3가지 분류 (카드 높이, 행 간격 충분히)
card(s, rx, Inches(3.25), Inches(5.8), Inches(1.45), accent=True)
section_head(s, '반환 3가지 분류', rx + Inches(0.15), Inches(3.32), Inches(5.5))
for li, (clr, lbl, desc) in enumerate([
    (SUCCESS,  'strengths',  '시장 상위 스킬 중 내가 보유'),
    (DANGER,   'weaknesses', '시장 상위 스킬 중 내가 미보유'),
    (ACCENT2,  'unique',     '시장 목록 밖의 내 스킬 (차별화)'),
]):
    row_y = Inches(3.7) + li * Inches(0.38)
    pill(s, lbl, rx + Inches(0.15), row_y, color=clr, text_color=DARK_BG, width=Inches(1.4))
    body(s, desc, rx + Inches(1.65), row_y + Pt(3), Inches(4.0), size=11)

# 시각화 4종
card(s, rx, Inches(4.8), Inches(5.8), Inches(0.65))
section_head(s, '시각화 4종', rx + Inches(0.15), Inches(4.87), Inches(5.5))
body(s, '수직 막대(나 vs 풀)  ·  레이더(방사형)  ·  영역 곡선  ·  통합 막대',
     rx + Inches(0.15), Inches(5.15), Inches(5.5), size=11)


# ─────────────────────────────────────────────────────────────────────────────
# Slide 13: Feature 6 — 기업 분석
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Feature 6')
title(s, '기업 분석')
divider(s)

lx = Inches(0.7)
section_head(s, '목적', lx, Inches(1.75), Inches(5.7))
body(s, '특정 기업의 채용 패턴 분석 + 해당 기업 맞춤 Gap & 로드맵', lx, Inches(2.1), Inches(5.7), size=12, color=GRAY)
section_head(s, '처리 흐름', lx, Inches(2.5), Inches(5.7))
for i, (lbl, sub) in enumerate([
    ('기업 검색',    '이름 검색 → Company 노드 조회'),
    ('스킬 집계',    '기업 전체 공고 REQUIRES 스킬 집계 + 빈도'),
    ('Gap 분석',     '내 스킬 vs 기업 요구 스킬 → 커버리지 %'),
    ('로드맵 생성',  '비동기 task_id 반환 (roadmap 재사용)'),
]):
    flow_step(s, lbl, sub, lx, Inches(2.88) + i * Inches(0.72), Inches(5.7), arrow=(i < 3))

rx = Inches(6.8)
section_head(s, '반환 데이터', rx, Inches(1.75), Inches(5.8))
card(s, rx, Inches(2.1), Inches(5.8), Inches(0.65), accent=True)
add_text(s, 'coverage %', rx + Inches(0.15), Inches(2.16), Inches(5.5), Inches(0.5),
         size=24, bold=True, color=ACCENT2)
body(s, '기업 요구 스킬 커버리지', rx + Inches(0.15), Inches(2.52), Inches(5.5), size=11, color=GRAY)

card(s, rx, Inches(2.88), Inches(5.8), Inches(1.0))
section_head(s, 'missing_skills 정렬 기준', rx + Inches(0.15), Inches(2.95), Inches(5.5))
body(s, '해당 기업 공고에 등장한 횟수 (job_count)', rx + Inches(0.15), Inches(3.33), Inches(5.5), size=11)
body(s, '스킬 중요도 (importance_score)', rx + Inches(0.15), Inches(3.65), Inches(5.5), size=11)
body(s, '→ 이 기업이 가장 자주 요구하는 스킬 순서', rx + Inches(0.15), Inches(3.97), Inches(5.5), size=11, color=ACCENT2)

card(s, rx, Inches(4.0), Inches(5.8), Inches(0.85))
section_head(s, '공고 목록 조회', rx + Inches(0.15), Inches(4.07), Inches(5.5))
body(s, 'GET /company/{name}/jobs  · 직군 필터 지원 (category 파라미터)', rx + Inches(0.15), Inches(4.45), Inches(5.5), size=11)
body(s, '기업별 모든 공고 + 요구 스킬 목록 반환', rx + Inches(0.15), Inches(4.77), Inches(5.5), size=11, color=GRAY)

callout(s, '로드맵 생성 로직을 공유 모듈로 재사용 — 기업 전용 Gap 기준 학습 순서 제공',
        Inches(0.7), Inches(5.8), Inches(11.93))


# ─────────────────────────────────────────────────────────────────────────────
# Slide 14: 알고리즘 선택 근거
# ─────────────────────────────────────────────────────────────────────────────
s = prs.slides.add_slide(BLANK)
slide_bg(s)
eyebrow(s, 'Summary')
title(s, '알고리즘 선택 근거')
divider(s)

table_on_slide(s,
    ['문제', '선택 알고리즘', '대안 대비 이유'],
    [
        ['스킬 의미 유사도', 'Sentence-Transformer',    'TF-IDF: 문자 수준, 동의어 처리 불가'],
        ['스킬 중심성 측정', 'GDS Weighted Degree',     'PageRank: 방향성 전파 가정, CO_OCCURS에 부적합'],
        ['스킬 군집 탐지',   'Louvain',                 'K-means: 그래프 구조 무시, K 사전 지정 필요'],
        ['공고 임베딩',      'GraphSAGE (Inductive)',   'GCN(Transductive): 신규 노드 추가 시 전체 재학습'],
        ['추천 탐색',        'GNN + Jaccard 두 단계',   'GNN 단독: 해석 어려움 / Jaccard 단독: 범위 좁음'],
        ['학습 순서',        'DAG 위상 정렬',           '중요도 정렬: 의존성 무시, 선행 건너뜀 가능'],
        ['자연어 설명',      'Gemini RAG + Rule fallback', '완전 규칙: 다양성 없음 / LLM 단독: 불안정'],
    ],
    Inches(0.7), Inches(1.7), Inches(11.93), h_row=Inches(0.35)
)

stat_w = Inches(2.88)
for i, (val, lbl) in enumerate([('5,000개','Neo4j 공고'),('1,613개','CO_OCCURS 엣지'),('128차원','GNN 임베딩'),('6가지','핵심 기능')]):
    cx = Inches(0.7) + i * (stat_w + Inches(0.05))
    card(s, cx, Inches(5.9), stat_w, Inches(0.95), accent=(i % 2 == 0))
    add_text(s, val, cx + Inches(0.1), Inches(5.96), stat_w - Inches(0.2), Inches(0.5),
             size=22, bold=True, color=SUCCESS if i < 2 else ACCENT2)
    body(s, lbl, cx + Inches(0.1), Inches(6.48), stat_w - Inches(0.2), size=11, color=GRAY)


# ── 저장 ──────────────────────────────────────────────────────────────────────
out_path = r'c:\Users\rbs01\Desktop\ne4j_cursor\JobFit_Presentation_v3.pptx'
prs.save(out_path)
print(f'Saved: {out_path}')
print(f'Slides: {len(prs.slides)}')
