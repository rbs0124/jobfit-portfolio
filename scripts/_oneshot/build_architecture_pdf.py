"""
JobFit 아키텍처 문서 PDF — 노션 톤, 표 기반 레이아웃 (ASCII 다이어그램 없음).

Requires: reportlab
Windows: 맑은 고딕 / 맑은 고딕 Bold 권장
"""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm, mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    ListFlowable,
    ListItem,
)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "JobFit-Architecture-Notion.pdf"

FONT_REG = "JFReg"
FONT_BD = "JFBold"

PAGE_W, PAGE_H = A4
MARGIN = 1.85 * cm
COL_W = PAGE_W - 2 * MARGIN

C_TEXT = colors.HexColor("#37352f")
C_MUTE = colors.HexColor("#787774")
C_LINE = colors.HexColor("#e3e2e0")
C_PAGE = colors.HexColor("#fbfbfa")
C_HR = colors.HexColor("#37352f")

# 레이어 배경 (낮은 채도, flat)
L_CLIENT_BG = colors.HexColor("#e8f3fc")
L_CLIENT_BR = colors.HexColor("#2383e2")
L_API_BG = colors.HexColor("#eef8f3")
L_API_BR = colors.HexColor("#0d8050")
L_NEO_BG = colors.HexColor("#f5f0fc")
L_NEO_BR = colors.HexColor("#6940a5")
L_PG_BG = colors.HexColor("#fff8ed")
L_PG_BR = colors.HexColor("#d9a006")
L_EXT_BG = colors.HexColor("#fdecea")
L_EXT_BR = colors.HexColor("#e03e3e")

C_TABLE_HEAD = colors.HexColor("#f7f6f3")


def register_fonts():
    malgun = Path(r"C:\Windows\Fonts\malgun.ttf")
    malgun_bd = Path(r"C:\Windows\Fonts\malgunbd.ttf")
    if not malgun.exists():
        raise SystemExit("한글 폰트 없음: C:\\Windows\\Fonts\\malgun.ttf")
    pdfmetrics.registerFont(TTFont(FONT_REG, str(malgun)))
    if malgun_bd.exists():
        pdfmetrics.registerFont(TTFont(FONT_BD, str(malgun_bd)))
    else:
        pdfmetrics.registerFont(TTFont(FONT_BD, str(malgun)))


def build():
    register_fonts()

    def sty(**kw):
        return ParagraphStyle(**kw)

    title = sty(name="title", fontName=FONT_BD, fontSize=26, leading=32, textColor=C_TEXT, spaceAfter=6, alignment=TA_LEFT)
    lead = sty(name="lead", fontName=FONT_REG, fontSize=12, leading=18, textColor=C_MUTE, spaceAfter=20)
    meta = sty(name="meta", fontName=FONT_REG, fontSize=9, leading=14, textColor=C_MUTE, spaceAfter=28)

    h2 = sty(name="h2", fontName=FONT_BD, fontSize=15, leading=22, textColor=C_TEXT, spaceBefore=22, spaceAfter=12,
             borderWidth=0, borderPadding=(0, 0, 4, 0), borderColor=C_HR)

    body = sty(name="body", fontName=FONT_REG, fontSize=11, leading=17.5, textColor=C_TEXT, spaceAfter=10)
    body_tight = sty(name="bt", fontName=FONT_REG, fontSize=11, leading=17.5, textColor=C_TEXT, spaceAfter=6)
    layer_body = sty(name="lb", fontName=FONT_REG, fontSize=10, leading=15.5, textColor=C_TEXT, spaceAfter=4)

    arrow = sty(name="arr", fontName=FONT_REG, fontSize=9, leading=14, textColor=C_MUTE, alignment=TA_CENTER, spaceAfter=4, spaceBefore=4)

    th = sty(name="th", fontName=FONT_BD, fontSize=10, leading=14, textColor=C_TEXT)
    td = sty(name="td", fontName=FONT_REG, fontSize=10, leading=15, textColor=C_TEXT)

    code = sty(name="code", fontName="Courier", fontSize=9, leading=13.5, textColor=C_TEXT, spaceAfter=10)

    story = []

    # --- Cover block ---
    story.append(Paragraph("JobFit 시스템 아키텍처", title))
    story.append(Paragraph(
        "그래프 DB · GNN · AI 멘토링 — 구조, 기술 선택 근거, 데이터·API 흐름을 정리한 내부 설계 문서입니다.",
        lead,
    ))
    story.append(Paragraph(
        "문서 날짜 2026-05-14 · 저장소 <b>CONCEPT.md</b> / 캔버스 <b>jobfit-architecture.canvas.tsx</b> 와 동기화",
        meta,
    ))

    def callout(title_txt: str, body_txt: str, kind: str = "info"):
        if kind == "warn":
            bg, left = colors.HexColor("#fff8e6"), colors.HexColor("#d9a006")
        else:
            bg, left = colors.HexColor("#ebf5ff"), colors.HexColor("#2383e2")
        cell = Paragraph(f"<b>{title_txt}</b><br/><br/>{body_txt}", body)
        t = Table([[cell]], colWidths=[COL_W])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg),
            ("LINEBEFORE", (0, 0), (0, -1), 3, left),
            ("BOX", (0, 0), (-1, -1), 0.5, C_LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 11),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 11),
            ("LEFTPADDING", (0, 0), (-1, -1), 13),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ]))
        story.append(t)
        story.append(Spacer(1, 14))

    def arch_cell(title_html: str, lines: list[str], bg, border_c, subtitle: str | None = None):
        parts = [f"<b>{title_html}</b>"]
        if subtitle:
            parts.append(f"<font color='#787774'>{subtitle}</font>")
        parts.extend(lines)
        para = Paragraph("<br/>".join(parts), layer_body)
        t = Table([[para]], colWidths=[COL_W])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), bg),
            ("BOX", (0, 0), (-1, -1), 1, border_c),
            ("TOPPADDING", (0, 0), (-1, -1), 12),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ("LEFTPADDING", (0, 0), (-1, -1), 14),
            ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ]))
        return t

    def arrow_row(label: str):
        return Table(
            [[Paragraph(label, arrow)]],
            colWidths=[COL_W],
            rowHeights=[16 * mm],
            style=TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]),
        )

    # --- 1 ---
    story.append(Paragraph("1 &nbsp; 이 시스템이 푸는 질문", h2))
    story.append(ListFlowable(
        [
            ListItem(Paragraph("<b>매칭</b> — 내 스킬과 의미적으로 맞는 공고는 무엇인가? (GNN + Jaccard)", body)),
            ListItem(Paragraph("<b>시장</b> — 시장·경쟁자 대비 내 스택 위치는 어디인가?", body)),
            ListItem(Paragraph("<b>성장</b> — 무엇을 어떤 순서로 배워야 하는가? (PREREQUISITE + 로드맵)", body)),
        ],
        bulletType="bullet", start="•", leftIndent=14, bulletFontName=FONT_REG,
    ))
    story.append(Spacer(1, 6))

    # --- 2 전체 구조 (표 기반, 정렬 고정) ---
    story.append(Paragraph("2 &nbsp; 전체 구조 (요약)", h2))
    story.append(Paragraph("아래는 데이터가 거쳐가는 <b>계층</b>입니다. 화살표 방향이 호출·저장 흐름입니다.", body_tight))
    story.append(Spacer(1, 4))

    story.append(arch_cell(
        "표현 계층 · 브라우저",
        [
            "React · Vite · Tailwind",
            "vis-network (Why 그래프) · Recharts (멘토 대시보드)",
            "화면: 공고 매칭 · AI 커리어 멘토 · 기업 분석",
        ],
        L_CLIENT_BG,
        L_CLIENT_BR,
        subtitle=None,
    ))
    story.append(arrow_row("↓ &nbsp; HTTP / HTTPS · JSON · (개발 시 Vite 프록시 :5173 → :8001)"))

    story.append(arch_cell(
        "애플리케이션 계층 · FastAPI (:8001)",
        [
            "라우터: 인증, 스킬, 공고, 트렌드, 로드맵, 기업, 설명(/explain)",
            "상태: GNN 가중치·Job 임베딩 인메모리 로드 · SkillNormalizer(지연 로드)",
            "배치: APScheduler · 트렌드 관련 작업(예: 매일 03:00)",
        ],
        L_API_BG,
        L_API_BR,
    ))
    story.append(arrow_row("↓ &nbsp; 드라이버 연결 (병렬)"))

    NEO_HTML = (
        "<b>Neo4j 5.x + GDS</b><br/>"
        "<font color='#787774'>그래프 본체</font><br/>"
        "Bolt 프로토콜 · Job / Skill / Company / User<br/>"
        "REQUIRES · CO_OCCURS · PREREQUISITE · HIRES · HAS_SKILL …<br/>"
        "GDS: Weighted Degree, Louvain → importance_score, cluster_id (PageRank·FastRP 미사용)"
    )
    PG_HTML = (
        "<b>PostgreSQL</b><br/>"
        "<font color='#787774'>인증 전용</font><br/>"
        "users · bcrypt 해시 · JWT 발급<br/>"
        "(그래프 탐색은 Neo4j, 로그인·토큰은 RDB)"
    )
    half = (COL_W - 4 * mm) / 2
    inner_neo = Table([[Paragraph(NEO_HTML, layer_body)]], colWidths=[half])
    inner_neo.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), L_NEO_BG),
        ("BOX", (0, 0), (-1, -1), 1, L_NEO_BR),
        ("TOPPADDING", (0, 0), (-1, -1), 12), ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    inner_pg = Table([[Paragraph(PG_HTML, layer_body)]], colWidths=[half])
    inner_pg.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), L_PG_BG),
        ("BOX", (0, 0), (-1, -1), 1, L_PG_BR),
        ("TOPPADDING", (0, 0), (-1, -1), 12), ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
        ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(Table([[inner_neo, inner_pg]], colWidths=[half, half]))
    story.append(Spacer(1, 3 * mm))

    story.append(arrow_row("↓ &nbsp; 서버에서 발신하는 외부 호출"))

    story.append(arch_cell(
        "외부 서비스",
        [
            "Google Gemini — PREREQUISITE 추출(Phase 2′), 로드맵 설명(옵션)",
            "pytrends 등 — 검색/트렌드 시계열(모멘텀·배치)",
        ],
        L_EXT_BG,
        L_EXT_BR,
    ))
    story.append(Spacer(1, 16))

    # --- 3 기술 근거 (compact cards as table) ---
    story.append(Paragraph("3 &nbsp; 핵심 기술 — 왜 이걸 쓰나", h2))

    reasons = [
        ("Neo4j", "취업은 관계데이터입니다. 다단계 JOIN 대신 경로 탐색이 자연스럽고, GDS로 Weighted Degree·Louvain을 같은 DB에서 돌립니다 (PageRank 방향성 가정이 CO_OCCURS 무향에 부적합)."),
        ("GNN", "키워드 일치가 아니라 Job·Skill을 같은 임베딩 공간에 둡니다. SAGEConv 2층 + 학습된 weights.pt로 Job 벡터를 만들고, 추론 시 코사인 유사도 + Jaccard로 재정렬합니다."),
        ("SBERT 정규화", "\"자바\"·\"k8s\"를 같은 Skill 노드로 묶기 위해 alias·정규식·SBERT·퍼지 순으로 canonical을 맞춥니다."),
        ("Gemini + PREREQUISITE", "공동등장(CO_OCCURS)만으로는 선후 관계를 알 수 없습니다. LLM이 선수 엣지를 제안하고, 위상정렬로 학습 순서를 만듭니다."),
        ("vis-network", "Neovis.js는 브라우저에 DB 자격증명이 노출됩니다. API가 준 서브그래프만 받아 렌더링합니다."),
        ("PostgreSQL", "비밀번호·JWT는 ACID가 중요합니다. Neo4j User 노드는 그래프 연결용으로 분리합니다."),
    ]
    r_cells = []
    for name, desc in reasons:
        r_cells.append([
            Paragraph(f"<b>{name}</b>", td),
            Paragraph(desc, td),
        ])
    hdr_r = [Paragraph("항목", th), Paragraph("한 줄 근거", th)]
    tbl_r = Table([hdr_r] + r_cells, colWidths=[2.8 * cm, COL_W - 2.8 * cm])
    tbl_r.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), FONT_REG, 10),
        ("FONT", (0, 0), (-1, 0), FONT_BD, 10),
        ("BACKGROUND", (0, 0), (-1, 0), C_TABLE_HEAD),
        ("TEXTCOLOR", (0, 0), (-1, -1), C_TEXT),
        ("GRID", (0, 0), (-1, -1), 0.5, C_LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(tbl_r)
    story.append(Spacer(1, 6))
    callout(
        "GNN 입·출력 요약",
        "Skill: SBERT 384차원 · Job: TF-IDF+SVD 128차원 · Company: 범주+클러스터 특성 · 출력 Job 128차원 임베딩 · Link prediction 학습 후 서빙.",
    )

    # --- 4 흐름 ---
    story.append(Paragraph("4 &nbsp; 주요 요청 흐름", h2))
    flow_rows = [
        ["기능", "흐름"],
        [
            "공고 매칭",
            "입력 스킬 정규화 → SBERT 평균 벡터 → 저장된 Job 임베딩과 유사도 → Jaccard 재정렬 → Top-N → Why 시 /explain/job 서브그래프",
        ],
        [
            "AI 커리어 멘토",
            "직무+스킬 → /trends/skills · /competitor/compare 병렬 → /roadmap/start + 상태 폴링 → Gap의 PREREQUISITE 위상정렬 + 설명",
        ],
        [
            "기업 분석",
            "기업 목록/검색 → 해당 기업 공고·REQUIRES 스킬 집계 → Gap·커버리지 → 백그라운드 로드맵 task",
        ],
    ]
    fbody = [[Paragraph(flow_rows[0][0], th), Paragraph(flow_rows[0][1], th)]]
    for a, b in flow_rows[1:]:
        fbody.append([Paragraph(a, td), Paragraph(b, td)])
    tbl_f = Table(fbody, colWidths=[2.8 * cm, COL_W - 2.8 * cm])
    tbl_f.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_TABLE_HEAD),
        ("FONT", (0, 1), (-1, -1), FONT_REG, 10),
        ("FONT", (0, 0), (-1, 0), FONT_BD, 10),
        ("GRID", (0, 0), (-1, -1), 0.5, C_LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.append(tbl_f)
    story.append(Spacer(1, 16))

    # --- 5 파이프라인 ---
    story.append(Paragraph("5 &nbsp; 데이터 파이프라인 (Phase)", h2))
    ph = [
        ["P", "스크립트", "설명"],
        ["1", "run_phase1.py", "원본 로드 · 스킬 추출·정규화 산출물"],
        ["2", "run_phase2.py", "Neo4j 제약·인덱스 · 노드/엣지 적재"],
        ["3", "run_phase3.py", "GDS: Weighted Degree, Louvain (PageRank·FastRP 미사용)"],
        ["2′", "run_phase2prime.py", "Gemini → PREREQUISITE 작성"],
        ["4", "run_phase4.py", "PyG GNN 학습 → weights.pt, embeddings.npy"],
        ["7", "run_phase7.py", "오프라인 평가(Ablation 등)"],
    ]
    pr = []
    pr.append([Paragraph(ph[0][0], th), Paragraph(ph[0][1], th), Paragraph(ph[0][2], th)])
    for row in ph[1:]:
        pr.append([Paragraph(row[0], td), Paragraph(row[1], code), Paragraph(row[2], td)])
    tbl_p = Table(pr, colWidths=[1 * cm, 4.2 * cm, COL_W - 5.2 * cm])
    tbl_p.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_TABLE_HEAD),
        ("GRID", (0, 0), (-1, -1), 0.5, C_LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(tbl_p)
    story.append(Spacer(1, 14))

    # --- 6 API ---
    story.append(Paragraph("6 &nbsp; 주요 HTTP API (발췌)", h2))
    api_lines = (
        "POST /auth/register · /auth/login<br/>"
        "POST /skills/normalize · GET /skills/suggest<br/>"
        "POST /jobs/match · /jobs/gap · /explain/job<br/>"
        "GET /trends/skills · /trends/rising · /trends/clusters<br/>"
        "POST /competitor/compare<br/>"
        "POST /roadmap/start · GET /roadmap/status/{task_id}<br/>"
        "GET /company/list · GET /company/{name}/jobs · POST /company/analyze<br/>"
        "GET /health"
    )
    story.append(Paragraph(api_lines, code))
    story.append(Spacer(1, 8))

    # --- 7 한계 ---
    story.append(Paragraph("7 &nbsp; 운영 시 알아둘 제약", h2))
    callout("데이터 규모", "현재 소표본이면 GNN이 직군 차이를 거의 학습하지 못해 추천 순위가 비슷해질 수 있습니다. 전체 데이터 적재 후 Phase 1~4 재실행이 필요합니다.", "warn")
    callout("Gemini 쿼터", "한도 초과 시 로드맵 설명은 규칙 기반 fallback 문장으로 대체됩니다.", "warn")
    callout("PREFERS 엣지", "스키마·기획에는 포함될 수 있으나 샘플 적재에서는 생략됐을 수 있습니다. 전체 데이터에서 보완하세요.", "info")

    # --- 8 실행 ---
    story.append(Paragraph("8 &nbsp; 로컬 실행", h2))
    story.append(Paragraph(
        "백엔드(프로젝트 루트): &nbsp; <font face='Courier'>python run_server.py</font>"
        "&nbsp;· 개발 시 <font face='Courier'>python run_server.py --reload</font><br/>"
        "프론트: &nbsp; <font face='Courier'>cd frontend &amp;&amp; npm run dev</font><br/>"
        "PDF 재생성: &nbsp; <font face='Courier'>python scripts/build_architecture_pdf.py</font>",
        body,
    ))

    def on_page(canv, doc):
        canv.saveState()
        canv.setFillColor(C_PAGE)
        canv.rect(0, 0, PAGE_W, PAGE_H, fill=1, stroke=0)
        canv.setFont(FONT_REG, 8.5)
        canv.setFillColor(C_MUTE)
        canv.drawRightString(PAGE_W - MARGIN, 12 * mm, f"JobFit · {doc.page}")
        canv.restoreState()

    doc = BaseDocTemplate(
        str(OUT),
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=2 * cm,
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=on_page)])
    doc.build(story)
    print("Wrote:", OUT)


if __name__ == "__main__":
    build()
