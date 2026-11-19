"""
Why 버튼: 추천 근거 서브그래프
- POST /explain/job : job_id + user_skills → 프론트 vis-network용 nodes/edges JSON

[의도된 설계 — A2-6, A7-2 한계 명시]
본 모듈이 반환하는 것은 *post-hoc 그래프 컨텍스트* 다. 즉:
  - Neo4j 의 (User skills)-(Job)-(Skill) 과 비슷한 국내 공고에서 함께 요구된 스킬(_related_edges)을 수동 조립하여 보여줌.
  - 추천 모델(GraphSAGE)이 실제로 "어떤 경로에 attention 했는지" 와는 무관.
GNNExplainer / Integrated Gradients 같은 model-faithful explanation 은 미구현.
따라서 "왜 이 공고가 추천됐는가" 라는 사용자 질문에 대한 답은 모델 내부 동작이 아닌
"이 공고와 사용자 스킬 사이의 관련 그래프 정보" 로 한정된다.
모델 attention faithfulness 가 필요하면 REFACTORING_PROPOSAL 의 별도 작업(Integrated Gradients) 필요.
"""

import logging
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.api.deps import get_skill_normalizer, neo4j_session
from src.api.routers.jobs import SERVICE_JOB_SOURCE

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/explain", tags=["explain"])

# L2: 공유 캐시 alias
_get_normalizer = get_skill_normalizer


def _related_edges(neo4j, job_id: str, category: str, skills: list[str], top: int = 10) -> list[dict]:
    rows = neo4j.run(
        """
        MATCH (j:Job {source: $src, category: $cat})-[:REQUIRES|PREFERS]->(a:Skill)
        WHERE a.name IN $sk AND j.job_id <> $jid
        WITH j, collect(DISTINCT a.name) AS hit WHERE size(hit) >= $m
        MATCH (j)-[:REQUIRES|PREFERS]->(b:Skill) WHERE NOT b.name IN $sk
        WITH b.name AS dst, count(DISTINCT j) AS n, collect(hit) AS hits
        RETURN dst, n, hits ORDER BY n DESC, dst LIMIT $top
        """,
        src=SERVICE_JOB_SOURCE, cat=category, sk=skills, jid=job_id, m=min(2, len(skills)), top=top,
    )
    out = []
    for r in rows:
        src, c = Counter(a for h in r["hits"] for a in h).most_common(1)[0]
        out.append({"src": src, "dst": r["dst"], "count": c, "jobs": r["n"]})
    return out


class ExplainRequest(BaseModel):
    job_id: str
    skills: list[str]


@router.post("/job")
def explain_job(
    req: ExplainRequest,
    neo4j=Depends(neo4j_session),
):
    """
    Why 버튼: 왜 이 공고가 추천됐는가?
    1. 공고 요구 스킬 조회
    2. 유저 스킬과 교집합 (matched) / 차집합 (missing) 계산
    3. 같은 직군 비슷한 국내 공고(스킬 2개 이상 겹침)에서 함께 요구된 스킬 상위 10개 포함
    4. vis-network 렌더링용 graph.nodes / graph.edges JSON 반환
    """
    normalizer = _get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)
    user_set = set(canonical)

    # 공고 스킬 조회 (v0.2: REQUIRES + PREFERS — 우대 스킬은 type/weight 로 구분)
    result = neo4j.run(
        """
        MATCH (j:Job {job_id: $jid})-[r:REQUIRES|PREFERS]->(s:Skill)
        RETURN j.title AS title, j.category AS category,
               s.name AS skill, r.weight AS weight, type(r) AS rel_type,
               s.importance_score AS importance
        """,
        jid=req.job_id,
    )
    rows = [dict(r) for r in result]
    if not rows:
        raise HTTPException(status_code=404, detail="공고를 찾을 수 없습니다")

    job_title = rows[0]["title"]
    job_category = rows[0]["category"]
    job_skills = {r["skill"]: r for r in rows}

    matched = user_set & set(job_skills.keys())
    missing = set(job_skills.keys()) - user_set

    # 2026-11-20: 관련 스킬 = 같은 직군 국내 공고 중 이 공고 스킬이 2개 이상 겹치는 '비슷한 공고'에서 함께 요구된 스킬 상위 10개.
    # 이전 CO_OCCURS(해외 6만 건 중심) 상위 30쌍은 백엔드 공고에 CSS·C++ 이 붙고, 같은 쌍을 양방향으로 두 번 셌다.
    # 각 관련 스킬은 비슷한 공고에서 가장 많이 함께 나온 공고 스킬 하나와 잇는다. count = 그 둘이 함께 나온 공고 수.
    co_edges = _related_edges(neo4j, req.job_id, job_category, list(job_skills.keys()))

    # vis-network용 노드/엣지 구성
    nodes = []
    edges = []

    # 공고 노드
    nodes.append({
        "id": f"job:{req.job_id}",
        "label": job_title,
        "type": "job",
        "category": job_category,
    })

    # 스킬 노드
    all_node_names = set(job_skills.keys())
    for e in co_edges:
        all_node_names.add(e["src"])
        all_node_names.add(e["dst"])

    for name in all_node_names:
        info = job_skills.get(name, {})
        nodes.append({
            "id": f"skill:{name}",
            "label": name,
            "type": "skill",
            "status": "matched" if name in matched else ("missing" if name in missing else "related"),
            "importance": round(info.get("importance") or 0.0, 3),
        })

    # REQUIRES / PREFERS 엣지
    for name, info in job_skills.items():
        edges.append({
            "from": f"job:{req.job_id}",
            "to": f"skill:{name}",
            "type": info.get("rel_type") or "REQUIRES",
            "weight": info.get("weight", 1.0),
        })

    # CO_OCCURS 엣지
    for e in co_edges:
        edges.append({
            "from": f"skill:{e['src']}",
            "to": f"skill:{e['dst']}",
            "type": "CO_OCCURS",
            "count": e["count"],
        })

    job_skill_set = set(job_skills.keys())
    union_size = len(user_set | job_skill_set)
    jaccard = len(matched) / union_size if union_size else 0.0
    # 2026-11-12: gnn_score(공고 노드 임베딩 기준, 개발 중 폐기한 방식) 제거.
    # 화면의 점수는 /jobs/match 응답의 score·sim·role_fit(실제 순위 기준)을 쓴다.

    return {
        "job_id": req.job_id,
        "job_title": job_title,
        "category": job_category,
        "matched_skills": list(matched),
        "missing_skills": list(missing),
        "jaccard_score": round(jaccard, 4),
        "graph": {"nodes": nodes, "edges": edges},
    }
