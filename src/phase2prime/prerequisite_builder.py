"""
Phase 2': PREREQUISITE 엣지 구축
[A] cluster_id 기반 그룹핑 → 같은 클러스터 내 스킬만 Gemini 배치 요청
    저장: PREREQUISITE {source:"llm", confidence:"high"}
[B] LLM 미커버 쌍 → Degree Heuristic 보완
    저장: PREREQUISITE {source:"degree_heuristic"}
[C] networkx 사이클 감지 → parallel:true 마킹 (엣지 삭제 X)
"""

import json
import logging
import os
import time
from itertools import combinations
from typing import Optional

import networkx as nx
from neo4j import Driver

logger = logging.getLogger(__name__)


# ── [A] Gemini LLM 배치 ──────────────────────────────────────────────────────

GEMINI_PROMPT = """다음은 IT 기술 스킬 목록입니다. 각 쌍에 대해 학습 선행 관계가 있는지 판단하세요.

스킬 목록: {skills}

각 쌍에 대해 아래 JSON 배열 형식으로만 응답하세요:
[
  {{"from": "선행 스킬", "to": "후행 스킬"}},
  ...
]

규칙:
- "from"을 먼저 배워야 "to"를 배울 수 있는 경우만 포함
- 선행 관계가 없거나 불분명하면 포함하지 마세요
- 병렬 학습 가능한 경우도 포함하지 마세요
- 반드시 JSON 배열만 반환하세요 (설명 없이)
"""


def _call_gemini(skills: list[str], api_key: str, max_retries: int = 3) -> list[dict]:
    """Gemini API 호출 → PREREQUISITE 관계 추출"""
    try:
        from google import genai
        client = genai.Client(api_key=api_key)

        prompt = GEMINI_PROMPT.format(skills=", ".join(skills))

        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"), contents=prompt
                )
                text = response.text.strip()

                # JSON 배열 파싱
                import re
                match = re.search(r"\[.*?\]", text, re.DOTALL)
                if match:
                    pairs = json.loads(match.group())
                    # 유효한 쌍만 필터 (from/to 모두 입력 스킬에 있어야 함)
                    skill_set = set(skills)
                    valid = [
                        p for p in pairs
                        if isinstance(p, dict)
                        and p.get("from") in skill_set
                        and p.get("to") in skill_set
                        and p["from"] != p["to"]
                    ]
                    return valid
            except Exception as e:
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    logger.warning(f"Gemini 호출 실패: {e}")
    except ImportError:
        logger.warning("google-genai 미설치 (pip install google-genai)")
    return []


def build_prerequisite_llm(
    driver: Driver,
    api_key: str,
    min_cluster_size: int = 2,
) -> dict[tuple[str, str], str]:
    """
    cluster_id 기반 그룹핑 후 Gemini 배치 요청.
    같은 클러스터 내 스킬끼리만 처리 → 도메인 혼재 방지 + API 비용 절감.
    Returns: {(from, to): "llm"} 매핑
    """
    # 클러스터별 스킬 조회
    with driver.session() as session:
        results = session.run(
            """
            MATCH (s:Skill)
            RETURN s.name AS name, s.cluster_id AS cluster_id
            ORDER BY cluster_id
            """
        )
        rows = [(r["name"], r["cluster_id"]) for r in results]

    # 클러스터별 그룹핑
    clusters: dict[int, list[str]] = {}
    for name, cid in rows:
        clusters.setdefault(cid, []).append(name)

    llm_pairs: dict[tuple[str, str], str] = {}
    total_clusters = len(clusters)

    for cid, skills in clusters.items():
        if len(skills) < min_cluster_size:
            logger.debug(f"클러스터 {cid}: 스킬 {len(skills)}개 < {min_cluster_size}, 스킵")
            continue

        logger.info(f"클러스터 {cid} ({len(skills)}개 스킬): Gemini 요청 중...")
        pairs = _call_gemini(skills, api_key)

        for p in pairs:
            llm_pairs[(p["from"], p["to"])] = "llm"

        logger.info(f"  → {len(pairs)}개 PREREQUISITE 관계 추출")
        time.sleep(0.5)  # rate limit 방지

    logger.info(f"LLM 전체: {len(llm_pairs)}개 PREREQUISITE 쌍 추출")
    return llm_pairs


# ── [A2] 동시출현 비대칭 조건확률 (데이터 네이티브, 주 신호) ──────────────────

def _decide_prerequisite(
    a: str,
    b: str,
    co: int,
    dfa: int,
    dfb: int,
    min_support: int,
    min_confidence: float,
    min_asymmetry: float,
) -> Optional[tuple[str, str, float, int]]:
    """
    한 쌍(a, b)의 선행 방향을 비대칭 조건확률로 결정.
    P(A|B) = co/df(B): B를 요구한 공고가 A도 요구할 확률.
    P(A|B)가 크고 P(B|A)가 작으면 A가 더 근본적 → A가 B의 선행(A→B).

    Returns: (from, to, confidence, support) 또는 None(관계 없음/병렬).
    """
    if co < min_support or dfa == 0 or dfb == 0:
        return None
    p_a_given_b = co / dfb
    p_b_given_a = co / dfa
    if max(p_a_given_b, p_b_given_a) < min_confidence:
        return None  # 둘 다 약한 동반 → 관계 아님
    asym = p_a_given_b - p_b_given_a
    if abs(asym) < min_asymmetry:
        return None  # 비대칭 약함 → 병렬, 순서 없음
    if asym > 0:
        return (a, b, round(p_a_given_b, 4), co)  # A → B
    return (b, a, round(p_b_given_a, 4), co)      # B → A


def build_prerequisite_cooccurrence(
    driver: Driver,
    min_support: int = 3,
    min_confidence: float = 0.3,
    min_asymmetry: float = 0.1,
) -> dict[tuple[str, str], dict]:
    """
    REQUIRES 동시출현의 비대칭 조건확률로 선행관계 추론 (LLM 불필요).
    예: React 공고는 거의 JS도 요구(P 높음), JS 공고는 React 없는 게 많음(P 낮음)
        → JS가 React의 선행.

    Returns: {(from, to): {"confidence": float, "support": int, "source": "cooccurrence"}}
    """
    with driver.session() as session:
        df_rows = session.run(
            """
            MATCH (s:Skill)<-[:REQUIRES]-(j:Job)
            RETURN s.name AS name, count(DISTINCT j) AS df
            """
        )
        df = {r["name"]: r["df"] for r in df_rows}

        co_rows = session.run(
            """
            MATCH (a:Skill)<-[:REQUIRES]-(j:Job)-[:REQUIRES]->(b:Skill)
            WHERE a.name < b.name
            RETURN a.name AS a, b.name AS b, count(DISTINCT j) AS co
            """
        )
        pairs = [(r["a"], r["b"], r["co"]) for r in co_rows]

    directed: dict[tuple[str, str], dict] = {}
    n_parallel = 0
    for a, b, co in pairs:
        decided = _decide_prerequisite(
            a, b, co, df.get(a, 0), df.get(b, 0),
            min_support, min_confidence, min_asymmetry,
        )
        if decided is None:
            if co >= min_support:
                n_parallel += 1
            continue
        frm, to, conf, support = decided
        directed[(frm, to)] = {"confidence": conf, "support": support, "source": "cooccurrence"}

    logger.info(
        f"동시출현 PREREQUISITE: 방향성 {len(directed)}개, 병렬(순서없음) {n_parallel}개 "
        f"(support≥{min_support}, conf≥{min_confidence}, asym≥{min_asymmetry})"
    )
    return directed


def save_prerequisite_directed(
    driver: Driver,
    directed: dict[tuple[str, str], dict],
    parallel_edges: set[tuple[str, str]],
) -> int:
    """
    방향성 PREREQUISITE 저장. confidence는 float(조건확률), parallel은 사이클 마킹.
    재실행 idempotent: 기존 cooccurrence 엣지 삭제 후 재적재.
    """
    records = [
        {
            "from": frm,
            "to": to,
            "confidence": meta["confidence"],
            "support": meta["support"],
            "source": meta.get("source", "cooccurrence"),
            "parallel": (frm, to) in parallel_edges,
        }
        for (frm, to), meta in directed.items()
    ]

    with driver.session() as session:
        session.run("MATCH ()-[r:PREREQUISITE {source:'cooccurrence'}]->() DELETE r")
        if records:
            session.run(
                """
                UNWIND $records AS r
                MATCH (a:Skill {name: r.from})
                MATCH (b:Skill {name: r.to})
                MERGE (a)-[p:PREREQUISITE]->(b)
                SET p.source     = r.source,
                    p.confidence = r.confidence,
                    p.support    = r.support,
                    p.parallel   = r.parallel
                """,
                records=records,
            )

    n_parallel = sum(1 for r in records if r["parallel"])
    logger.info(f"동시출현 PREREQUISITE 저장: {len(records)}개 (parallel:true {n_parallel}개)")
    return len(records)


# ── [B] Degree Heuristic 보완 ────────────────────────────────────────────────

def build_prerequisite_heuristic(
    driver: Driver,
    llm_covered: set[tuple[str, str]],
) -> dict[tuple[str, str], str]:
    """
    LLM이 커버 못한 스킬 쌍 중 degree 차이가 큰 경우 선행관계 추론.
    낮은 degree(덜 알려진) 스킬이 높은 degree(많이 쓰이는) 스킬의 선행.
    단, 같은 클러스터 내 쌍에만 적용.
    """
    with driver.session() as session:
        results = session.run(
            """
            MATCH (s:Skill)
            RETURN s.name AS name,
                   s.importance_score AS score,
                   s.cluster_id AS cluster_id
            """
        )
        skills = [(r["name"], r["score"] or 0.0, r["cluster_id"]) for r in results]

    # 클러스터별 그룹핑
    clusters: dict[int, list[tuple[str, float]]] = {}
    for name, score, cid in skills:
        clusters.setdefault(cid, []).append((name, score))

    heuristic_pairs: dict[tuple[str, str], str] = {}

    for cid, skill_scores in clusters.items():
        if len(skill_scores) < 2:
            continue
        for (a, score_a), (b, score_b) in combinations(skill_scores, 2):
            if (a, b) in llm_covered or (b, a) in llm_covered:
                continue
            # degree 차이가 충분히 클 때만 (2배 이상)
            if score_a == 0 and score_b == 0:
                continue
            if score_b > score_a * 2:
                # b가 더 중요 → a가 선행
                heuristic_pairs[(a, b)] = "degree_heuristic"
            elif score_a > score_b * 2:
                heuristic_pairs[(b, a)] = "degree_heuristic"

    logger.info(f"Degree Heuristic: {len(heuristic_pairs)}개 보완 쌍 생성")
    return heuristic_pairs


# ── [C] 사이클 감지 + parallel:true 마킹 ────────────────────────────────────

def detect_and_mark_cycles(
    all_pairs: dict[tuple[str, str], str],
    driver: Driver,
) -> dict[tuple[str, str], str]:
    """
    networkx 사이클 감지 → 엣지 삭제 대신 parallel:true 마킹.
    사이클 내 confidence 최저(source=degree_heuristic) 엣지를 마킹.
    위상정렬 시 parallel:true 엣지 제외 → DAG 유지.
    """
    G = nx.DiGraph()
    for (src, dst) in all_pairs:
        G.add_edge(src, dst)

    try:
        cycles = list(nx.simple_cycles(G))
    except Exception:
        cycles = []

    parallel_edges: set[tuple[str, str]] = set()
    for cycle in cycles:
        # 사이클 내 엣지 중 heuristic 우선 마킹, 없으면 첫 번째 엣지
        cycle_edges = [(cycle[i], cycle[(i + 1) % len(cycle)]) for i in range(len(cycle))]
        heuristic_in_cycle = [
            e for e in cycle_edges
            if all_pairs.get(e) == "degree_heuristic"
        ]
        to_mark = heuristic_in_cycle if heuristic_in_cycle else [cycle_edges[0]]
        for e in to_mark:
            parallel_edges.add(e)

    if cycles:
        logger.info(f"사이클 {len(cycles)}개 감지 → {len(parallel_edges)}개 엣지 parallel:true 마킹")
    else:
        logger.info("사이클 없음")

    return parallel_edges


# ── Neo4j 적재 ───────────────────────────────────────────────────────────────

def save_prerequisite_edges(
    driver: Driver,
    all_pairs: dict[tuple[str, str], str],
    parallel_edges: set[tuple[str, str]],
) -> int:
    records = [
        {
            "from": src,
            "to": dst,
            "source": source,
            "confidence": "high" if source == "llm" else "medium",
            "parallel": (src, dst) in parallel_edges,
        }
        for (src, dst), source in all_pairs.items()
    ]

    with driver.session() as session:
        session.run(
            """
            UNWIND $records AS r
            MATCH (a:Skill {name: r.from})
            MATCH (b:Skill {name: r.to})
            MERGE (a)-[p:PREREQUISITE]->(b)
            SET p.source     = r.source,
                p.confidence = r.confidence,
                p.parallel   = r.parallel
            """,
            records=records,
        )

    logger.info(f"PREREQUISITE 엣지 {len(records)}개 저장 완료")
    return len(records)
