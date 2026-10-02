"""
Phase 3: GDS 알고리즘 실행
1. CO_OCCURS 그래프 투영 (UNDIRECTED + count 가중치)
2. Weighted Degree → Skill.importance_score
3. Louvain → Skill.cluster_id (random seed 고정)
4. n_clusters 상수 저장 → config/model_config.json
"""

import json
import logging
from pathlib import Path

from neo4j import Driver

logger = logging.getLogger(__name__)

GRAPH_NAME = "co-occurs-graph"
LOUVAIN_SEED = 42
MODEL_CONFIG_PATH = Path("config/model_config.json")


def drop_graph_if_exists(driver: Driver) -> None:
    with driver.session() as session:
        exists = session.run(
            "CALL gds.graph.exists($name) YIELD exists RETURN exists",
            name=GRAPH_NAME,
        ).single()["exists"]
        if exists:
            session.run("CALL gds.graph.drop($name)", name=GRAPH_NAME)
            logger.info(f"기존 그래프 투영 '{GRAPH_NAME}' 삭제")


def project_cooccurs_graph(driver: Driver) -> dict:
    """
    CO_OCCURS 관계를 UNDIRECTED로 GDS에 투영.
    무향 처리 이유: CO_OCCURS는 스킬 공동 등장 관계로 방향성 없음.
    PageRank 대신 Weighted Degree 사용 근거이기도 함.
    """
    with driver.session() as session:
        result = session.run(
            """
            CALL gds.graph.project(
              $name,
              'Skill',
              {
                CO_OCCURS: {
                  orientation: 'UNDIRECTED',
                  properties: { count: { defaultValue: 1 } }
                }
              }
            )
            YIELD graphName, nodeCount, relationshipCount
            RETURN graphName, nodeCount, relationshipCount
            """,
            name=GRAPH_NAME,
        ).single()

        stats = {
            "graph_name": result["graphName"],
            "node_count": result["nodeCount"],
            "relationship_count": result["relationshipCount"],
        }
        logger.info(
            f"그래프 투영 완료: nodes={stats['node_count']}, "
            f"rels={stats['relationship_count']}"
        )
        return stats


def run_weighted_degree(driver: Driver) -> int:
    """
    Weighted Degree → Skill.importance_score
    무향 CO_OCCURS에서 각 스킬의 가중합 연결강도를 측정.
    """
    with driver.session() as session:
        result = session.run(
            """
            CALL gds.degree.write($name, {
              relationshipWeightProperty: 'count',
              writeProperty: 'importance_score'
            })
            YIELD nodePropertiesWritten, computeMillis
            RETURN nodePropertiesWritten, computeMillis
            """,
            name=GRAPH_NAME,
        ).single()

        written = result["nodePropertiesWritten"]
        ms = result["computeMillis"]
        logger.info(f"Weighted Degree 완료: {written}개 스킬 importance_score 저장 ({ms}ms)")
        return written


def run_louvain(driver: Driver, seed: int = LOUVAIN_SEED) -> dict:
    """
    Louvain 커뮤니티 탐지 → Skill.cluster_id
    seed 고정 필수: 비결정적 알고리즘이므로 재현성 보장.
    n_clusters 결과를 model_config.json에 저장.
    """
    with driver.session() as session:
        # GDS 2.27은 Louvain seed 파라미터 미지원
        # 대신 한 번 실행 후 cluster_id를 DB에 저장하면 값이 고정됨 (재현성 보장)
        result = session.run(
            """
            CALL gds.louvain.write($name, {
              relationshipWeightProperty: 'count',
              writeProperty: 'cluster_id',
              consecutiveIds: true
            })
            YIELD nodePropertiesWritten, communityCount, computeMillis
            RETURN nodePropertiesWritten, communityCount, computeMillis
            """,
            name=GRAPH_NAME,
        ).single()

        n_clusters = result["communityCount"]
        written = result["nodePropertiesWritten"]
        ms = result["computeMillis"]
        logger.info(
            f"Louvain 완료: {written}개 스킬 cluster_id 저장, "
            f"클러스터 수={n_clusters} ({ms}ms)"
        )
        return {"n_clusters": n_clusters, "nodes_written": written}


def save_model_config(n_clusters: int, louvain_seed: int = LOUVAIN_SEED) -> None:
    """
    n_clusters를 model_config.json에 저장.
    GNN 학습(Phase 4) 시 Company 피처 차원 결정에 사용.
    재학습 시 이 값과 동일해야 피처 차원 일치 보장.
    """
    MODEL_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)

    existing = {}
    if MODEL_CONFIG_PATH.exists():
        with open(MODEL_CONFIG_PATH, encoding="utf-8") as f:
            existing = json.load(f)

    # v0.2: PREFERS 엣지는 우대 스킬이 있는 소스(Dice 등)에서만 생성됨 (graph_loader.load_prefers_edges)
    # skill_feat_dim 은 클러스터 one-hot 때문에 가변 → Phase4 가 실제 값으로 덮어씀 (아래 386 은 초기값)
    existing.update({
        "n_clusters": n_clusters,
        "louvain_seed": louvain_seed,
        "gds_graph_name": GRAPH_NAME,
        "skill_embedding_dim": 384,
        "skill_feat_dim": 386,
        "gnn_hidden_dim": 256,
        "gnn_output_dim": 128,
        "cold_start_min_skills": 5,
        "requires_weight": 1.0,
    })
    # 혹시 기존에 prefers_weight가 있으면 제거
    existing.pop("prefers_weight", None)

    with open(MODEL_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)

    logger.info(f"model_config.json 저장: n_clusters={n_clusters}")


def freeze_louvain(driver: Driver, out_path: Path | None = None) -> dict:
    """
    E3: 현재 DB의 cluster_id를 JSON으로 스냅샷 저장 (Louvain 재현성 보장).
    Louvain은 비결정적이므로 최초 1회 실행 후 결과를 동결해야 한다.

    사용법:
        1. run_phase3.py 최초 실행 → cluster_id가 Neo4j에 기록됨
        2. freeze_louvain() 호출 → data/processed/louvain_frozen.json 저장
        3. 이후 apply_frozen_louvain() 으로 재실행 없이 동일 cluster_id 복원 가능

    Returns: {"n_clusters": int, "skills_frozen": int}
    """
    if out_path is None:
        # 하드코딩 금지 — PROJECT_ROOT 기반 (다른 머신/CI 호환)
        from src.common.project_config import get_processed_dir
        out_path = get_processed_dir() / "louvain_frozen.json"

    with driver.session() as session:
        rows = list(session.run(
            "MATCH (s:Skill) WHERE s.cluster_id IS NOT NULL "
            "RETURN s.name AS name, s.cluster_id AS cluster_id"
        ))

    if not rows:
        logger.warning("freeze_louvain: cluster_id 있는 스킬 없음 — Louvain 먼저 실행 필요")
        return {"n_clusters": 0, "skills_frozen": 0}

    snapshot = {r["name"]: r["cluster_id"] for r in rows}
    n_clusters = len(set(snapshot.values()))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"cluster_id_map": snapshot, "n_clusters": n_clusters}, f,
                  ensure_ascii=False, indent=2)

    logger.info(f"Louvain 동결 완료: {len(snapshot)}개 스킬, {n_clusters}개 클러스터 → {out_path}")
    return {"n_clusters": n_clusters, "skills_frozen": len(snapshot)}


def apply_frozen_louvain(driver: Driver, snapshot_path: Path | None = None) -> dict:
    """
    E3: 동결된 Louvain 결과를 Neo4j에 재적용.
    Louvain을 다시 실행하지 않고 저장된 cluster_id를 복원.

    Returns: {"applied": int}
    """
    if snapshot_path is None:
        from src.common.project_config import get_processed_dir
        snapshot_path = get_processed_dir() / "louvain_frozen.json"

    if not snapshot_path.exists():
        raise FileNotFoundError(f"동결 파일 없음: {snapshot_path} — freeze_louvain() 먼저 실행하세요")

    with open(snapshot_path, encoding="utf-8") as f:
        data = json.load(f)

    cluster_map = data.get("cluster_id_map", {})
    records = [{"name": k, "cluster_id": v} for k, v in cluster_map.items()]

    with driver.session() as session:
        session.run(
            """
            UNWIND $records AS r
            MATCH (s:Skill {name: r.name})
            SET s.cluster_id = r.cluster_id
            """,
            records=records,
        )

    logger.info(f"apply_frozen_louvain: {len(records)}개 스킬 cluster_id 복원 완료")
    return {"applied": len(records)}


def print_top_skills(driver: Driver, top_n: int = 10) -> None:
    """importance_score 상위 스킬 출력 (확인용)"""
    with driver.session() as session:
        results = session.run(
            """
            MATCH (s:Skill)
            RETURN s.name AS name,
                   s.importance_score AS score,
                   s.cluster_id AS cluster
            ORDER BY score DESC
            LIMIT $top_n
            """,
            top_n=top_n,
        )
        logger.info(f"importance_score 상위 {top_n}개 스킬:")
        for r in results:
            logger.info(
                f"  [{r['cluster']:3d}] {r['name']:30s} score={r['score']:.2f}"
            )
