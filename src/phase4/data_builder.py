"""
Phase 4: Neo4j → PyG HeteroData 변환

노드 피처:
  Skill   : SBERT 384d (skill_embeddings.npy)
  Job     : TF-IDF + SVD 128d (description에서 계산)
  Company : [업종 임베딩(20d) + 규모(4d) + 공고수(1d) + cluster_vec(n_clusters d)]
  User    : 스킬 임베딩 평균 (서빙 시 동적 계산, 학습 시 미포함)

엣지:
  (Job, REQUIRES, Skill)      ← positive
  (Company, HIRES, Job)
  (Skill, rev_REQUIRES, Job)  ← 역방향
"""

import json
import logging
import pickle
from pathlib import Path

import numpy as np
import torch
from neo4j import Driver
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from torch_geometric.data import HeteroData

logger = logging.getLogger(__name__)

# [데이터 경로 정책] 하드코딩 금지 — project_config 의 PROJECT_ROOT 기반 헬퍼 사용
# 이유: data/ 폴더는 .gitignore 대상이라 다른 머신/CI 에서 위치가 달라질 수 있음.
#       환경변수 또는 config/paths.json 로 override 가능.
from src.common.project_config import get_processed_dir, PROJECT_ROOT
PROCESSED_DIR = get_processed_dir()
MODEL_CONFIG_PATH = PROJECT_ROOT / "config" / "model_config.json"


def _load_n_clusters() -> int:
    # E6: default 통일 — gds_algorithms.py 저장값과 일치시킴
    if MODEL_CONFIG_PATH.exists():
        with open(MODEL_CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        n = cfg.get("n_clusters")
        if n is None:
            logger.warning("model_config.json에 n_clusters 없음 — 16 사용 (Phase 3 먼저 실행 필요)")
            return 16
        return int(n)
    logger.warning("model_config.json 없음 — n_clusters=16 사용 (Phase 3 먼저 실행 필요)")
    return 16


def _industry_to_vec(industry: str) -> list[float]:
    """업종 → 20d one-hot (최대 20개 업종)"""
    industries = [
        "Technology", "Finance", "Healthcare", "Retail", "Manufacturing",
        "Education", "Consulting", "Media", "Energy", "Telecom",
        "Other", "", "", "", "", "", "", "", "", "",
    ]
    vec = [0.0] * 20
    if industry in industries:
        vec[industries.index(industry)] = 1.0
    else:
        vec[10] = 1.0  # Other
    return vec


def build_hetero_data(driver: Driver) -> tuple[HeteroData, dict]:
    """
    Neo4j → PyG HeteroData 변환.
    Returns: (data, node_id_map)
    """
    n_clusters = _load_n_clusters()

    # ── 1. Skill 노드 ─────────────────────────────────────────────────────
    # 데이터 미존재 시 명시적 FileNotFoundError ([데이터 경로 정책])
    sbert_path = PROCESSED_DIR / "skill_embeddings.npy"
    cano_path  = PROCESSED_DIR / "canonical_skills.json"
    if not sbert_path.exists() or not cano_path.exists():
        raise FileNotFoundError(
            f"Phase 1 산출물 누락: {sbert_path} / {cano_path}\n"
            "→ run_phase1.py 먼저 실행하거나 config/paths.json 의 processed_dir 확인."
        )
    skill_embs = np.load(sbert_path)
    with open(cano_path, encoding="utf-8") as f:
        canonical_skills = json.load(f)

    # C15 정합성 검증: skill_embeddings.npy 의 i번째 행 == canonical_skills[i] 의 임베딩
    # Phase 1이 다른 순서로 저장하면 모든 학습이 잘못된 매핑으로 진행되는 silent corruption.
    if skill_embs.shape[0] != len(canonical_skills):
        raise RuntimeError(
            f"skill_embeddings.npy 행 수({skill_embs.shape[0]}) != "
            f"canonical_skills.json 길이({len(canonical_skills)}). "
            "Phase 1 산출물이 일관되지 않음 — 재실행 필요."
        )
    # 차원 검증 (SBERT all-MiniLM-L6-v2 = 384)
    if skill_embs.shape[1] != 384:
        logger.warning(
            f"skill_embeddings 차원 {skill_embs.shape[1]} != 384 (SBERT 표준). "
            "다른 인코더 사용 중인지 확인."
        )

    skill_to_idx = {name: i for i, name in enumerate(canonical_skills)}

    with driver.session() as session:
        skill_rows = session.run(
            "MATCH (s:Skill) RETURN s.name AS name, s.importance_score AS score, "
            "s.cluster_id AS cluster_id ORDER BY s.name"
        )
        db_skills = {r["name"]: dict(r) for r in skill_rows}

    # E2: importance_score + cluster_id_norm을 SBERT 임베딩에 append
    # L4: Phase 3 미실행 시 NULL → silent zero feature가 되므로 명시적 측정/경고
    null_importance = sum(
        1 for s in canonical_skills
        if s in db_skills and (db_skills[s].get("score") is None)
    )
    null_cluster = sum(
        1 for s in canonical_skills
        if s in db_skills and (db_skills[s].get("cluster_id") is None)
    )
    not_in_db = sum(1 for s in canonical_skills if s not in db_skills)
    n_canonical = len(canonical_skills)
    if not_in_db:
        logger.warning(
            f"canonical_skills {not_in_db}/{n_canonical}개가 Neo4j에 없음 → "
            "Phase 2 적재 누락 가능성. 해당 스킬은 0 feature로 학습됨."
        )
    if null_importance > n_canonical * 0.3:
        logger.error(
            f"importance_score NULL {null_importance}/{n_canonical}건 (>30%) — "
            "Phase 3 (gds_algorithms) 미실행. E2 importance feature가 모두 0이 되어 "
            "학습은 정상 진행되지만 새 feature 효과는 0. Phase 3 먼저 실행 권장."
        )
    if null_cluster > n_canonical * 0.3:
        logger.error(
            f"cluster_id NULL {null_cluster}/{n_canonical}건 (>30%) — "
            "Phase 3 Louvain 미실행. cluster_norm feature 모두 0."
        )

    # canonical_skills 순서로 importance/cluster 정렬
    max_importance = max(
        (db_skills[s].get("score") or 0.0 for s in canonical_skills if s in db_skills),
        default=1.0,
    ) or 1.0
    max_cluster = max(
        (db_skills[s].get("cluster_id") or 0 for s in canonical_skills if s in db_skills),
        default=1,
    ) or 1

    extra_feats = []
    for name in canonical_skills:
        info = db_skills.get(name, {})
        importance_norm = float(info.get("score") or 0.0) / max_importance
        cluster_norm    = float(info.get("cluster_id") or 0) / max_cluster
        extra_feats.append([importance_norm, cluster_norm])

    extra_tensor = torch.tensor(extra_feats, dtype=torch.float)  # (N_skills, 2)
    skill_feat   = torch.cat(
        [torch.tensor(skill_embs, dtype=torch.float), extra_tensor], dim=1
    )  # (N_skills, 386)

    # ── 2. Job 노드 (TF-IDF + SVD 128d) ───────────────────────────────────
    with driver.session() as session:
        job_rows = list(session.run(
            "MATCH (j:Job) RETURN j.job_id AS job_id, j.title AS title, "
            "j.description AS description, j.category AS category, "
            "j.company AS company ORDER BY j.job_id"
        ))

    job_ids = [r["job_id"] for r in job_rows]
    job_to_idx = {jid: i for i, jid in enumerate(job_ids)}
    job_categories = [r["category"] for r in job_rows]

    # Group split용 job_groups (company × title_template 해시). 호환성 유지:
    # 기존 node_id_map에 키만 추가하므로 기존 train·서빙 코드는 영향 0.
    from src.phase4.splitter import job_group_id
    job_groups = [job_group_id(r.get("company"), r.get("title")) for r in job_rows]

    descriptions = [
        f"{r['title']} {r['description'] or ''}" for r in job_rows
    ]

    # [A1-6/7/8 한계 — 미해결]
    # TF-IDF + SVD 가 *전체 job description* 으로 fit 됨. 즉 group split 으로 train/val 을
    # 분리해도 val job 의 description 통계가 train 의 TF-IDF dictionary / SVD basis 에 들어감
    # → Job node feature 차원의 약한 leakage 잔존.
    # 완전 차단하려면:
    #   (1) trainer 가 group split 결과를 data_builder 로 거꾸로 전달 → train job indices 로만 fit
    #   (2) val job 은 fit 결과로 transform 만
    # 이는 data_builder ↔ trainer 양방향 흐름 + HeteroData 재빌드 필요한 구조 변경.
    # 본 라운드는 link prediction target (REQUIRES) 차단에 집중 — TF-IDF 누수는 영향 작음.
    # 추가 한계 (A1-6 한국어): stop_words="english" 가 한국어 description 대부분을 의미 없게
    # 만든다. multilingual SBERT 기반 Job feature 는 REFACTORING_PROPOSAL Step 3.
    if len(descriptions) >= 2:
        n_components = min(128, len(descriptions) - 1)
        tfidf = TfidfVectorizer(max_features=500, stop_words="english")
        tfidf_mat = tfidf.fit_transform(descriptions)
        svd = TruncatedSVD(n_components=n_components, random_state=42)
        job_mat = svd.fit_transform(tfidf_mat)
        # 128d로 패딩
        if job_mat.shape[1] < 128:
            pad = np.zeros((job_mat.shape[0], 128 - job_mat.shape[1]))
            job_mat = np.hstack([job_mat, pad])
    else:
        job_mat = np.random.randn(len(job_ids), 128).astype(np.float32)

    job_feat = torch.tensor(job_mat, dtype=torch.float)

    # ── 3. Company 노드 ────────────────────────────────────────────────────
    with driver.session() as session:
        company_rows = list(session.run(
            "MATCH (c:Company) RETURN c.name AS name, c.industry AS industry, "
            "c.size_vec AS size_vec, c.job_count AS job_count, "
            "c.cluster_vec AS cluster_vec ORDER BY c.name"
        ))

    company_ids = [r["name"] for r in company_rows]
    company_to_idx = {name: i for i, name in enumerate(company_ids)}

    company_feats = []
    for r in company_rows:
        industry_vec = _industry_to_vec(r["industry"] or "Other")   # 20d
        size_vec = list(r["size_vec"] or [0.0, 0.0, 0.0, 0.0])       # 4d
        job_count = [float(r["job_count"] or 1)]                      # 1d
        cluster_vec = list(r["cluster_vec"] or [0.0] * n_clusters)   # n_clusters d
        if len(cluster_vec) < n_clusters:
            cluster_vec += [0.0] * (n_clusters - len(cluster_vec))
        cluster_vec = cluster_vec[:n_clusters]
        feat = industry_vec + size_vec + job_count + cluster_vec
        company_feats.append(feat)

    company_feat = torch.tensor(company_feats, dtype=torch.float)

    # ── 4. 엣지 인덱스 ────────────────────────────────────────────────────
    with driver.session() as session:
        req_rows = list(session.run(
            "MATCH (j:Job)-[:REQUIRES]->(s:Skill) "
            "RETURN j.job_id AS job_id, s.name AS skill"
        ))
        hires_rows = list(session.run(
            "MATCH (c:Company)-[:HIRES]->(j:Job) "
            "RETURN c.name AS company, j.job_id AS job_id"
        ))
        # E1: CO_OCCURS 엣지 (무향이지만 DB는 단방향 저장 → 양방향 로드)
        co_rows = list(session.run(
            "MATCH (a:Skill)-[:CO_OCCURS]->(b:Skill) "
            "RETURN a.name AS src, b.name AS dst"
        ))
        # E1: PREREQUISITE 엣지 (선수 스킬, 존재 시)
        prereq_rows = list(session.run(
            "MATCH (a:Skill)-[:PREREQUISITE]->(b:Skill) "
            "RETURN a.name AS src, b.name AS dst"
        ))

    # Job→Skill REQUIRES
    req_src, req_dst = [], []
    for r in req_rows:
        if r["job_id"] in job_to_idx and r["skill"] in skill_to_idx:
            req_src.append(job_to_idx[r["job_id"]])
            req_dst.append(skill_to_idx[r["skill"]])

    # Company→Job HIRES
    hires_src, hires_dst = [], []
    for r in hires_rows:
        if r["company"] in company_to_idx and r["job_id"] in job_to_idx:
            hires_src.append(company_to_idx[r["company"]])
            hires_dst.append(job_to_idx[r["job_id"]])

    # E1: Skill↔Skill CO_OCCURS (양방향 추가)
    co_src, co_dst = [], []
    for r in co_rows:
        if r["src"] in skill_to_idx and r["dst"] in skill_to_idx:
            sa, sb = skill_to_idx[r["src"]], skill_to_idx[r["dst"]]
            co_src.extend([sa, sb])   # 양방향
            co_dst.extend([sb, sa])

    # E1: Skill→Skill PREREQUISITE (단방향)
    pre_src, pre_dst = [], []
    for r in prereq_rows:
        if r["src"] in skill_to_idx and r["dst"] in skill_to_idx:
            pre_src.append(skill_to_idx[r["src"]])
            pre_dst.append(skill_to_idx[r["dst"]])

    # ── 5. HeteroData 조립 ────────────────────────────────────────────────
    data = HeteroData()

    data["skill"].x   = skill_feat
    data["job"].x     = job_feat
    data["company"].x = company_feat

    data["job", "requires", "skill"].edge_index = torch.tensor(
        [req_src, req_dst], dtype=torch.long
    )
    data["skill", "rev_requires", "job"].edge_index = torch.tensor(
        [req_dst, req_src], dtype=torch.long
    )
    data["company", "hires", "job"].edge_index = torch.tensor(
        [hires_src, hires_dst], dtype=torch.long
    )

    # E1: CO_OCCURS — 데이터 있을 때만 추가
    if co_src:
        data["skill", "co_occurs", "skill"].edge_index = torch.tensor(
            [co_src, co_dst], dtype=torch.long
        )
        logger.info(f"CO_OCCURS 엣지: {len(co_src) // 2}쌍 ({len(co_src)}방향)")
    else:
        logger.warning("CO_OCCURS 엣지 없음 — Phase 2 완료 후 재실행 필요")

    # E1 + C11: PREREQUISITE — 데이터 있을 때만 추가
    if pre_src:
        data["skill", "prerequisite", "skill"].edge_index = torch.tensor(
            [pre_src, pre_dst], dtype=torch.long
        )
        logger.info(f"PREREQUISITE 엣지: {len(pre_src)}개")
    else:
        # [A4-1, A4-2 의도된 동작]
        # Phase 2'(run_phase2prime.py) 미실행 시 PREREQUISITE = 0 → prerequisite conv skip.
        # logger.error 로 명시하지만 hard stop 은 하지 않는 이유:
        #   - 졸업작품 환경: PREREQUISITE 가 LLM 보강 의존 → Gemini API key 미발급 시
        #     학습 자체가 막혀버리면 데모 불가
        #   - PREREQUISITE 가 없어도 (REQUIRES + CO_OCCURS + HIRES) 만으로 GNN 학습은 정상 진행
        #   - "PREREQUISITE 효과" 는 ablation 으로 별도 측정 (B2-2)
        # 운영 환경에서 PREREQUISITE 가 핵심이라면 별도 가드 (sys.exit) 추가 권장.
        logger.error(
            "PREREQUISITE 엣지 0개 — Phase 2'(run_phase2prime.py) 미실행 가능성. "
            "model.py에 정의된 prerequisite SAGEConv는 학습 신호 0으로 작동한다."
        )

    node_id_map = {
        "skill": skill_to_idx,
        "job": job_to_idx,
        "company": company_to_idx,
        "job_categories": job_categories,
        "job_groups": job_groups,             # NEW: group split용. trainer가 옵션으로 사용
        "canonical_skills": canonical_skills,
    }

    logger.info(
        f"HeteroData 구성 완료: "
        f"skill={skill_feat.shape}(SBERT+importance+cluster), "
        f"job={job_feat.shape}, company={company_feat.shape}"
    )
    logger.info(
        f"엣지: requires={len(req_src)}, hires={len(hires_src)}, "
        f"co_occurs_pairs={len(co_src)//2 if co_src else 0}, "
        f"prerequisite={len(pre_src)}"
    )
    return data, node_id_map
