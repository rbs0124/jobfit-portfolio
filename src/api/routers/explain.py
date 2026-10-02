"""
Why 버튼: 추천 근거 서브그래프
- POST /explain/job : job_id + user_skills → 프론트 vis-network용 nodes/edges JSON

[의도된 설계 — A2-6, A7-2 한계 명시]
본 모듈이 반환하는 것은 *post-hoc 그래프 컨텍스트* 다. 즉:
  - Neo4j 의 (User skills)-(Job)-(Skill)-(CO_OCCURS Skill) 서브그래프를 수동 조립하여 보여줌.
  - 추천 모델(GraphSAGE)이 실제로 "어떤 경로에 attention 했는지" 와는 무관.
GNNExplainer / Integrated Gradients 같은 model-faithful explanation 은 미구현.
따라서 "왜 이 공고가 추천됐는가" 라는 사용자 질문에 대한 답은 모델 내부 동작이 아닌
"이 공고와 사용자 스킬 사이의 관련 그래프 정보" 로 한정된다.
모델 attention faithfulness 가 필요하면 REFACTORING_PROPOSAL 의 별도 작업(Integrated Gradients) 필요.
"""

import logging
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.api.deps import get_model_store, get_skill_normalizer, ModelStore, neo4j_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/explain", tags=["explain"])

# L2: 공유 캐시 alias
_get_normalizer = get_skill_normalizer


class ExplainRequest(BaseModel):
    job_id: str
    skills: list[str]


@router.post("/job")
def explain_job(
    req: ExplainRequest,
    store: Annotated[ModelStore, Depends(get_model_store)],
    neo4j=Depends(neo4j_session),
):
    """
    Why 버튼: 왜 이 공고가 추천됐는가?
    1. 공고 요구 스킬 조회
    2. 유저 스킬과 교집합 (matched) / 차집합 (missing) 계산
    3. CO_OCCURS 엣지로 연결된 주변 스킬 (2-hop Egocentric) 포함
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

    # CO_OCCURS 1-hop (연결 강도 상위 10개만)
    co_result = neo4j.run(
        """
        MATCH (a:Skill)-[r:CO_OCCURS]-(b:Skill)
        WHERE a.name IN $skills
        RETURN a.name AS src, b.name AS dst, r.count AS count
        ORDER BY r.count DESC
        LIMIT 30
        """,
        skills=list(job_skills.keys()),
    )
    co_edges = [dict(r) for r in co_result]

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
    # A2-4 수정: inline mean → ModelStore 단일 헬퍼로 통일
    gnn_score = None
    if store.ready and canonical:
        user_emb = store.encode_user_via_gnn(canonical)
        if user_emb is not None:
            job_idx_map = store.node_id_map.get("job", {})
            if req.job_id in job_idx_map:
                job_emb = store.job_embeddings[job_idx_map[req.job_id]]
                u = user_emb / (np.linalg.norm(user_emb) + 1e-9)
                j = job_emb / (np.linalg.norm(job_emb) + 1e-9)
                gnn_score = round(float(np.dot(u, j)), 4)

    return {
        "job_id": req.job_id,
        "job_title": job_title,
        "category": job_category,
        "matched_skills": list(matched),
        "missing_skills": list(missing),
        "jaccard_score": round(jaccard, 4),
        "gnn_score": gnn_score,
        "graph": {"nodes": nodes, "edges": edges},
    }
