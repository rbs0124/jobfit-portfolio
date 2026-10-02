"""
Phase 4: Neo4j → PyG HeteroData 변환

노드 피처:
  Skill   : SBERT 384d (skill_embeddings.npy)
  Job     : TF-IDF + SVD 128d (description에서 계산)
  Company : [업종 임베딩(20d) + 규모(4d) + 공고수(1d) + cluster_vec(n_clusters d)]
  User    : 스킬 임베딩 평균 (서빙 시 동적 계산, 학습 시 미포함)

v0.2 변경점
  - 피처 스케일: Company job_count 원값(평균 ~200) → log1p + 열 표준화 / Job TF-IDF·SVD → 평균 제거 + 전역 스케일
    (모든 노드 임베딩이 한 방향으로 쏠리는 붕괴(평균 방향 길이 0.9998)의 유력 원인 제거)
  - Skill cluster_id: id/max 연속값(의미 없는 순서) → 연속 재번호 후 one-hot
  - Phase3 미실행 가드: 초기값(importance 0.0, cluster -1)도 '미실행'으로 판정 (기존엔 None 만 검사해서 경고가 안 떴음)
  - group split 기준 선택: JOBFIT_GROUP_MODE = auto(기본) | title | company_title | template
  - PREFERS 엣지는 REQUIRES 관계에 합쳐 메시지 전달·링크예측 positive 로 사용 (가중 구분은 V3/서빙에서)

엣지:
  (Job, REQUIRES, Skill)      ← positive
  (Company, HIRES, Job)
  (Skill, rev_REQUIRES, Job)  ← 역방향
"""

import json
import logging
import pickle
from collections import Counter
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

    # E2: importance_score + cluster 피처를 SBERT 임베딩에 append
    # v0.2: Phase2 가 importance_score=0.0, cluster_id=-1 로 초기화하므로 그 값도 '미실행'으로 판정
    def _missing_score(v):
        return v is None or float(v) == 0.0

    def _missing_cluster(v):
        return v is None or int(v) < 0

    null_importance = sum(1 for s in canonical_skills if s in db_skills and _missing_score(db_skills[s].get("score")))
    null_cluster = sum(1 for s in canonical_skills if s in db_skills and _missing_cluster(db_skills[s].get("cluster_id")))
    not_in_db = sum(1 for s in canonical_skills if s not in db_skills)
    n_canonical = len(canonical_skills)
    if not_in_db:
        logger.warning(
            f"canonical_skills {not_in_db}/{n_canonical}개가 Neo4j에 없음 → "
            "Phase 2 적재 누락 가능성. 해당 스킬은 0 feature로 학습됨."
        )
    if null_importance > n_canonical * 0.3:
        logger.error(
            f"importance_score 미계산 {null_importance}/{n_canonical}건 (>30%) — Phase 3 미실행 가능성. "
            "run_phase3.py 를 먼저 실행하세요."
        )
    if null_cluster > n_canonical * 0.3:
        logger.error(
            f"cluster_id 미계산 {null_cluster}/{n_canonical}건 (>30%) — Phase 3 Louvain 미실행 가능성."
        )

    # importance: Weighted Degree 는 극단적으로 치우침 → log1p 후 최대값 정규화
    raw_imp = [
        0.0 if _missing_score(db_skills.get(s, {}).get("score")) else float(db_skills[s]["score"])
        for s in canonical_skills
    ]
    imp = np.log1p(np.asarray(raw_imp, dtype=np.float64))
    imp = imp / (imp.max() if imp.max() > 0 else 1.0)

    # cluster: Louvain community id 는 비연속 정수 → 연속 재번호 후 one-hot (미계산은 0 벡터)
    MAX_CLUSTER_ONEHOT = 64
    raw_cl = [db_skills.get(s, {}).get("cluster_id") for s in canonical_skills]
    cl_freq = Counter(int(c) for c in raw_cl if not _missing_cluster(c))
    # 큰 클러스터부터 번호 부여 → 64개 초과 시 '기타' 칸에는 작은 클러스터만 모임
    valid = sorted(cl_freq, key=lambda c: (-cl_freq[c], c))
    if len(valid) > MAX_CLUSTER_ONEHOT:
        logger.warning(f"클러스터 {len(valid)}개 > {MAX_CLUSTER_ONEHOT} — 초과분은 마지막 칸(기타)으로 합침")
    cl_index = {c: min(i, MAX_CLUSTER_ONEHOT - 1) for i, c in enumerate(valid)}
    n_cl = max(1, min(len(valid), MAX_CLUSTER_ONEHOT))
    cl_onehot = np.zeros((n_canonical, n_cl), dtype=np.float32)
    for i, c in enumerate(raw_cl):
        if not _missing_cluster(c):
            cl_onehot[i, cl_index[int(c)]] = 1.0

    extra = np.hstack([imp[:, None].astype(np.float32), cl_onehot])
    skill_feat = torch.cat(
        [torch.tensor(skill_embs, dtype=torch.float), torch.tensor(extra, dtype=torch.float)], dim=1
    )  # (N_skills, 384 + 1 + n_cl)

    # ── 2. Job 노드 (TF-IDF + SVD 128d) ───────────────────────────────────
    with driver.session() as session:
        job_rows = list(session.run(
            "MATCH (j:Job) RETURN j.job_id AS job_id, j.title AS title, "
            "j.description AS description, j.category AS category, "
            "j.company AS company, coalesce(j.source, 'kaggle') AS source ORDER BY j.job_id"
        ))

    job_ids = [r["job_id"] for r in job_rows]
    job_to_idx = {jid: i for i, jid in enumerate(job_ids)}
    job_categories = [r["category"] for r in job_rows]

    job_sources = [r["source"] for r in job_rows]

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
        tfidf = TfidfVectorizer(max_features=500, stop_words="english")
        tfidf_mat = tfidf.fit_transform(descriptions)
        # TruncatedSVD 는 n_components < n_features 필요 (어휘가 작은 데이터/스모크 테스트 대비)
        n_components = max(1, min(128, len(descriptions) - 1, tfidf_mat.shape[1] - 1))
        svd = TruncatedSVD(n_components=n_components, random_state=42)
        job_mat = svd.fit_transform(tfidf_mat)
        # v0.2: TF-IDF 는 음수가 없어 비중심화 SVD 첫 성분이 '모든 문서 공통 방향' → 평균 제거 + 전역 스케일
        job_mat = job_mat - job_mat.mean(axis=0, keepdims=True)
        job_mat = job_mat / (job_mat.std() + 1e-6)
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
        job_count = [float(np.log1p(r["job_count"] or 1))]            # 1d (v0.2: log1p)
        cluster_vec = list(r["cluster_vec"] or [0.0] * n_clusters)   # n_clusters d
        if len(cluster_vec) < n_clusters:
            cluster_vec += [0.0] * (n_clusters - len(cluster_vec))
        cluster_vec = cluster_vec[:n_clusters]
        feat = industry_vec + size_vec + job_count + cluster_vec
        company_feats.append(feat)

    company_feat = torch.tensor(company_feats, dtype=torch.float)
    if company_feat.shape[0] > 1:
        # v0.2: 열 표준화 — job_count 원값이 다른 0~1 피처를 압도해 모든 공고에 공통 성분을 주입하던 문제
        company_feat = (company_feat - company_feat.mean(0)) / (company_feat.std(0) + 1e-6)

    # ── 4. 엣지 인덱스 ────────────────────────────────────────────────────
    with driver.session() as session:
        req_rows = list(session.run(
            "MATCH (j:Job)-[:REQUIRES|PREFERS]->(s:Skill) "
            "RETURN DISTINCT j.job_id AS job_id, s.name AS skill ORDER BY job_id, skill"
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

    # ── 4b. Group split 기준 (v0.2) ────────────────────────────────────────
    from src.phase4.splitter import build_job_groups
    job_groups, group_mode = build_job_groups(job_rows, req_rows)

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
        "job_groups": job_groups,             # group split용
        "group_mode": group_mode,
        "job_sources": job_sources,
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
