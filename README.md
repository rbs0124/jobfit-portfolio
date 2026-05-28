# JobFit — 그래프 기반 채용 매칭 시스템

> **Neo4j + GraphSAGE GNN + SBERT 정규화 + 2-stage Retrieval** 기반의 스킬-공고 매칭 엔진.
> 졸업작품 / 학부 캡스톤 결과물.
> **현재 버전: `v0.1-prealpha` (학습 이전 초기 — 결함 박제 단계)**

[![Python](https://img.shields.io/badge/Python-3.10-blue.svg)](https://www.python.org/)
[![Neo4j](https://img.shields.io/badge/Neo4j-5.x-008CC1.svg)](https://neo4j.com/)
[![PyTorch](https://img.shields.io/badge/PyTorch-2.2+-EE4C2C.svg)](https://pytorch.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-009688.svg)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Status](https://img.shields.io/badge/Status-Pre--alpha-orange.svg)](#8-버전별-아카이브-phase-박제)

---

## ⚠️ 현재 단계 명시 (정직성)

이 저장소는 **학습 이전 초기 코드 (v0.1-prealpha)** 입니다. 다음 사항을 reviewer/사용자가 명시적으로 인지해야 합니다:

- ❌ Phase 1~4 풀 학습은 아직 실행되지 않음 — 모든 정량 metric (Recall@K, MRR, nDCG) 은 **미측정**
- ⚠️ 일부 데이터 누수 가능성이 의도적으로 **박제 상태**로 보존됨 (V4 비교용 baseline)
- ⚠️ "GNN 추천" 이라는 라벨은 **offline GNN 학습 + cached embedding cosine retrieval + Jaccard rerank** 의 정직한 표현
- ✅ 외부 감사 (R2~R4) 누적 33+15+13건 수정 완료. 의도/한계는 코드 주석 + `docs/` 에 명시

본 저장소의 가치는 **"완성된 모델"** 이 아니라 **"공학적 성숙 과정의 박제"** 에 있음.

---

## 📌 목차

1. [프로젝트 개요](#1-프로젝트-개요)
2. [시스템 아키텍처](#2-시스템-아키텍처)
3. [핵심 기술 스택 및 선정 이유](#3-핵심-기술-스택-및-선정-이유)
4. [설계적 모순(Gap) 및 트러블슈팅 기록](#4-설계적-모순gap-및-트러블슈팅-기록)
5. [실험 결과 — 3대 평가](#5-실험-결과--3대-평가)
6. [한계점 및 후속 연구 과제](#6-한계점-및-후속-연구-과제-honest-disclosure)
7. [재현 가이드](#7-재현-가이드)
8. [버전별 아카이브 (Phase 박제)](#8-버전별-아카이브-phase-박제)

---

## 1. 프로젝트 개요

### 1-1. 문제 정의

기존 채용 플랫폼은 **키워드 일치 기반** 검색이라 다음 한계를 가진다:

- **표기 차이**: "Python" 과 "파이썬", "k8s" 와 "Kubernetes" 를 다른 스킬로 취급
- **의미적 거리 미반영**: Backend ↔ DevOps 의 인접성, Python ↔ FastAPI 의 선후 관계를 모름
- **단일 metric**: 단순 overlap 으로 "거의 맞지만 1~2개 다른" 공고를 놓침
- **Cold-start**: 신규 사용자/공고에 대해 의미 있는 추천 불가

### 1-2. 핵심 가치 제안

> 보유 스킬을 입력하면 **GraphSAGE 로 학습된 임베딩 공간**에서 의미적으로 가까운 공고를 회수하고,
> **Jaccard 로 정밀 재정렬** 후 추천 + Gap 분석 + AI 학습 로드맵을 제공한다.

### 1-3. 주요 기능

| 기능 | 설명 |
|------|------|
| 공고 매칭 | 사용자 스킬 → Top-K 추천 공고 |
| Gap 분석 | 특정 공고 요구 스킬 vs 사용자 보유 스킬 비교 |
| AI 로드맵 | PREREQUISITE 그래프 기반 학습 순서 추천 (Phase 2' + Gemini 옵션) |
| 시장 트렌드 | 카테고리별 스킬 빈도 + pytrends 모멘텀 |
| 기업 분석 | 특정 기업 요구 스킬 집계 + Gap |
| 경쟁자 비교 | 동일 직군 사용자 평균 vs 본인 |
| 추천 이유 | post-hoc 그래프 컨텍스트 (REQUIRES + CO_OCCURS) |

---

## 2. 시스템 아키텍처

### 2-1. 데이터 흐름 (Phase 단위)

```
[Phase 1] 원본 CSV → 스킬 추출 + SBERT 정규화 → canonical_skills.json
                                                      ↓
[Phase 2] Neo4j 적재: Company → Job → REQUIRES → Skill ← CO_OCCURS
                                                      ↓
[Phase 3] GDS: Weighted Degree (importance_score) + Louvain (cluster_id)
                                                      ↓
[Phase 2'] (선택) PREREQUISITE: 비대칭 조건확률 + Gemini LLM 보강
                                                      ↓
[Phase 4] PyG HeteroGNN 학습 (REQUIRES, rev_REQUIRES, HIRES,
          CO_OCCURS, PREREQUISITE 5종 엣지) → weights.pt + embeddings.npy
                                                      ↓
[Phase 7] 평가: V1(keyword) / V2(Jaccard) / V3(weighted) / V4(GraphSAGE)
                                                      ↓
[Serving] FastAPI: cached embedding cosine retrieval → Jaccard re-rank
```

### 2-2. 컴포넌트 다이어그램

| 레이어 | 컴포넌트 | 역할 |
|--------|---------|------|
| Client | React + Vite + vis-network | 매칭 UI, Gap 분석, 로드맵 시각화 |
| API | FastAPI + Pydantic + JWT | REST + 인증 |
| ML | PyTorch + PyG (offline) + SBERT | GNN 학습 + 임베딩 캐싱 |
| Graph DB | Neo4j 5.x + GDS 2.6+ | Skill/Job/Company/User 노드 + 5종 엣지 |
| Relational DB | PostgreSQL 16+ | 사용자 계정, 스킬 프리셋 |
| Cache | LRU + TTLCache (in-process) | hot lookup 회피 |
| Scheduler | APScheduler | pytrends 일 1회 배치 |

### 2-3. 아키텍처 도면

> 본 단계(v0.1-prealpha) 에서는 다이어그램 자동 생성 스크립트가 `scripts/_oneshot/generate_architecture.py` 에 있음.
> 향후 `v0.3` 학습 후 시점에 도면 갱신 + `docs/img/` 폴더 신설 예정.

---

## 3. 핵심 기술 스택 및 선정 이유

> 단순 나열이 아닌 **"왜 이걸 골랐나"** — reviewer 의 가장 흔한 질문에 대한 답.

| 기술 | 대안 | 선정 이유 |
|------|------|--------|
| **Neo4j + GDS** | PostgreSQL 재귀 CTE, MongoDB | 다단계 경로 탐색이 SQL JOIN 5~6중첩 대비 O(1) 인덱싱. GDS 가 Louvain·Weighted Degree 를 같은 DB 에서 실행 |
| **GraphSAGE** | Node2Vec, GAT | Inductive (신규 노드 처리 가능). GAT 는 attention 학습 비용 큼 + 데이터 부족 시 noise |
| **Weighted Degree** (PageRank 아님) | PageRank, FastRP | CO_OCCURS 가 무향 그래프 → PageRank 의 방향성 전파 가정 부적합 |
| **SBERT MiniLM (384d)** | Word2Vec, FastText, OpenAI Ada | 경량 + 의미 유사도 우수 + 로컬 실행 (API 비용 0) |
| **2-stage Retrieval** | 단일 cosine, 단일 Jaccard | Stage 1 의미 회수 (recall) + Stage 2 직접 매칭 (precision + 해석성) |
| **FastAPI (sync def)** | Flask, Django | type-safe + OpenAPI 자동. 단순 라우터는 sync 가 더 빠름 |
| **PostgreSQL + Neo4j 분리** | 단일 DB | 인증/스킬 프리셋 = 관계형, 매칭 그래프 = 그래프 — 강점 분리 |
| **`docs/AUDIT_R*_RESPONSE.md`** | 단일 README | 외부 감사 라운드별 immutable 기록 — 발전 과정 추적 |

---

## 4. 설계적 모순(Gap) 및 트러블슈팅 기록

> **이 섹션이 reviewer 의 뺨을 때리는 곳.** "완성품" 이 아닌 "성숙 과정" 을 보여준다.

### 4-1. 누적 감사 라운드

| 라운드 | 외부 ID 그룹 | 결함 식별 | 즉시 수정 | 한계 인정 (코드 주석) |
|--------|----------|:------:|:------:|:------:|
| R2 | E1~E18 + D1~D15 | 33 | 28 | 5 |
| R3 | C1~C15 | 15 | 10 | 5 |
| R4 | A1~A7 (정밀) | 30+ | 13 | 17 |

상세는 [`docs/AUDIT_R3_RESPONSE.md`](docs/AUDIT_R3_RESPONSE.md), [`docs/AUDIT_R4_RESPONSE.md`](docs/AUDIT_R4_RESPONSE.md) 참조.

### 4-2. Before / After 비교표 (핵심 5건)

| ID | Before (결함) | After (수정) | 영향 |
|----|------------|-------------|------|
| **L1** GNN train/val 누수 | `mp_edge_dict` 가 전체 엣지 사용 → val edge 가 GNN 입력에 흘러들어감 | train-only message passing 그래프 별도 구성 | val_loss 가 generalization 측정 가능 |
| **C1** Dead model load | `weights.pt` load 만 하고 `model.forward()` 호출 0건 | `encode_user_via_gnn()` 헬퍼 추가, 라우터에서 진짜 호출 | 런타임 chain 통일 (mean 본질은 한계 명시) |
| **C4** Save artifacts 누수 | 전체 그래프 forward 결과를 평가에도 사용 → eval leakage | `embeddings_train_only.npy` 별도 저장 + `ModelStore.skill_embeddings_eval` 로드 + V4 default 사용 | 평가 단계 누수 차단 |
| **C6/C7** "수정된 척" 함정 | `--group-split`, `--smart-relevant` opt-in (default OFF) | default ON, `--legacy-*` 로 opt-out | 기본 실행만으로도 정직한 baseline |
| **A1-1** NameError 잠재 | `save_artifacts` logger 가 미정의 변수 참조 | 변수 명시 정의 + grep 검증 | 학습 직후 crash 차단 |

### 4-3. 결함 유형 분포

```
■■■■■■■■■■  데이터 누수 (5)
■■■■■■■■  유령 코드 (4)
■■■■■■■■  도메인 오매핑 (3)
■■■■■■  차원 mismatch (3)
■■■■■■■■  Silent Fallback (4)
■■■■■■■■■■■■■■■■  설계 결함 (8)
■■■■■■  인프라 결함 (3)
■■■■  문서 결함 (2)
```

### 4-4. 정직한 표현으로의 전환

| ❌ 부정확 (Before) | ✅ 정직 (After) |
|------------------|---------------|
| "런타임 GNN 으로 실시간 추천" | "Phase 4 에서 GraphSAGE 로 사전 학습된 임베딩을 캐싱. 서빙은 mean-pool + cosine retrieval + Jaccard re-rank" |
| "GNNExplainer 로 추천 이유 설명" | "추천 결과의 post-hoc 그래프 컨텍스트 (모델 attention faithfulness 미보장)" |
| "PageRank·FastRP 활용" | "Weighted Degree 사용 (CO_OCCURS 무향 → PageRank 부적합). FastRP 미사용 — GraphSAGE 로 대체" |

(전체 표는 [`docs/CHANGES.md`](docs/CHANGES.md) §7 참조)

---

## 5. 실험 결과 — 3대 평가

> **본 섹션은 v0.1-prealpha 단계에서 미측정 상태.**
> 학습 후 `v0.3.0-trained-baseline` 태그 시점에 채워질 예정.

### 5-1. Baseline 비교 (V1 ~ V4)

| 모델 | 설명 | Recall@10 | MRR | nDCG@10 |
|------|------|:--------:|:---:|:-------:|
| V1 (Keyword TF-IDF) | 키워드 코사인 | _학습 후 측정_ | _측정_ | _측정_ |
| V2 (Jaccard) | 스킬 셋 교집합/합집합 | _측정_ | _측정_ | _측정_ |
| V3 (Weighted Jaccard) | REQUIRES=1.0 / PREFERS=0.5 가중 | (V2와 동치 — PREFERS 데이터 부재. evaluator 자동 검출) | — | — |
| **V4 (GraphSAGE)** | GNN cached + Jaccard rerank | _측정_ | _측정_ | _측정_ |

평가 모드 (default): `group split + smart_relevant (jaccard_threshold=0.3)`
재현: `python run_phase7.py --n-samples 200`

### 5-2. Ablation Study (계획)

| 구성 | 측정 항목 | Default ON | Default OFF |
|------|---------|:--------:|:--------:|
| Group split (C6) | Recall@10 | _측정_ | _측정_ |
| Smart relevant (C7) | Recall@10 | _측정_ | _측정_ |
| Train-only embedding (C4) | Recall@10 | _측정_ | _측정_ |
| Hard negative ratio (D1) | val_loss | hard=0.3 | hard=0.0 |
| HeteroConv 엣지 (E1) | Recall@10 | 5종 | 3종 (REQUIRES only) |
| Skill feature (E2) | Recall@10 | 386d | 384d (SBERT only) |

### 5-3. Grid Search (계획)

| 하이퍼파라미터 | 후보 값 | 측정 metric |
|------------|--------|--------|
| SBERT threshold (Phase 1) | {0.75, 0.80, 0.85, 0.90} | canonical 수 + 동의어 정밀도 |
| hidden_dim | {128, 256, 512} | val MRR |
| output_dim | {64, 128, 256} | val MRR |
| learning rate | {1e-2, 1e-3, 1e-4} | 수렴 epoch + val loss |
| hard_ratio | {0.0, 0.3, 0.5} | val MRR |
| jaccard_threshold (LOO) | {0.2, 0.3, 0.4} | relevant 수 분포 + Recall |

---

## 6. 한계점 및 후속 연구 과제 (Honest Disclosure)

### 6-1. 의도된 한계 (설계 선택 — 논문 §한계로 명시)

| 항목 | 한계 | 정당화 |
|------|------|------|
| 서빙 시 runtime GNN forward 없음 | API 가 cached embedding + cosine 사용 | Pinterest PinSage / LinkedIn 등 산업 표준 inductive serving |
| User 표현 = mean-pool | SAGEConv 와 정확히 동치 아님 | 신규 user cold-start 대응 — 매 요청마다 retraining 불가능 |
| Job/User embedding 비대칭 | Job 은 GNN output, User 는 mean | inductive learning 의 필연 |
| 학습 BCE vs 서빙 cosine objective mismatch | YouTube DNN / PinSage 표준 패턴 | indirect alignment 학습 |
| 최종 rank = Jaccard | GNN 은 후보 회수만 | 2-stage retrieval & ranking — 해석성 + 정밀도 |

### 6-2. 미해결 결함 (구조적 변경 필요 — 별도 라운드)

| ID | 한계 | 해결 방향 |
|----|------|--------|
| A1-5 | CO_OCCURS/HIRES/PREREQUISITE 도 full graph (구조 edge leakage 잔존) | 모든 edge type 에서 val job/skill 관련 edge 제거 — HeteroData 재빌드 필요 |
| A1-6/7/8 | TF-IDF 전체 corpus fit (Job feature leakage) | data_builder ↔ trainer 양방향 흐름 + multilingual SBERT |
| A6-1 | roadmap task in-memory | Celery + Redis 이관 |
| A6-3 | 자동 테스트 부재 | pytest + Neo4j testcontainer + CI |
| C14 | SAGEConv 가 edge_attr 가중 미반영 | `WeightedSAGEConv` 커스텀 + 재학습 |

### 6-3. 후속 연구 과제

1. **User 노드 학습 그래프 포함** + InfoNCE alignment loss → runtime forward 가능
2. **Multi-edge 학습 신호** — BCE(REQUIRES) + margin(PREREQUISITE) + InfoNCE(CO_OCCURS)
3. **AsyncPG + Celery 이관** — 동시 처리 throughput 8x 향상 예상
4. **multilingual SBERT** — 한국어 description silent drop 해결
5. **mini-batch (LinkNeighborLoader)** — 25만 노드 OOM 회피
6. **GNNExplainer / Integrated Gradients** — 진짜 model-faithful explanation

상세 제안: [`docs/REFACTORING_PROPOSAL.md`](docs/REFACTORING_PROPOSAL.md)

---

## 7. 재현 가이드

### 7-1. 빠른 시작 (Mock — 5분)

```bash
git clone https://github.com/rbs0124/jobfit.git
cd jobfit
git checkout v0.1.0-prealpha           # 학습 이전 박제 상태 보기

python -m venv .venv
source .venv/bin/activate              # mac/linux
# .\.venv\Scripts\Activate.ps1         # windows
pip install -r requirements.txt
cp .env.example .env                   # 시크릿 채우기

# Neo4j Desktop 2 기동 (별도)
# PostgreSQL 기동 (docker run -d -e POSTGRES_USER=jobfit ...)

python run_phase1.py
python run_phase2.py --reset
python run_phase3.py
python run_phase4_mock.py              # ← 랜덤 임베딩으로 API 검증
uvicorn src.api.main:app --port 8001
```

### 7-2. 풀 학습 (CPU 3~6h / GPU 30분)

```bash
python run_all_phases.py               # group split + smart relevant ON (default)
# 비교용 (이전 inflated baseline 측정):
# python run_all_phases.py --legacy-split
```

### 7-3. 상세 절차

[`docs/SETUP.md`](docs/SETUP.md) + [`docs/VERSION_LOCK.md`](docs/VERSION_LOCK.md) 참조.

---

## 8. 버전별 아카이브 (Phase 박제)

> reviewer 가 발전 과정을 직접 추적할 수 있도록 단계별로 박제.

| 태그 | 시점 | 상태 | 측정 metric |
|------|------|------|----------|
| `v0.1.0-prealpha` | **← 현재** | 결함 박제 (학습 이전, 의도/한계 주석 명시) | 미측정 |
| `v0.2.0-r4-applied` | R4 감사 완료 | 누적 수정 적용 | 미측정 |
| `v0.3.0-trained-baseline` | 풀 학습 후 | metric 첫 확정 (V1~V4 ablation) | 예정 |
| `v0.4.0-honest-final` | 최종 | WeightedSAGEConv + group split + multi-edge loss | 예정 |
| `v1.0.0-paper` | 논문 제출 | immutable signed tag | 예정 |

각 단계 코드 확인: `git checkout <태그명>`

브랜치 전략 상세: [`docs/PROJECT_MANIFESTO.md`](docs/PROJECT_MANIFESTO.md) §3 참조

---

## 📚 참고 문서 (docs/)

| 파일 | 용도 |
|------|------|
| [`PROJECT_MANIFESTO.md`](docs/PROJECT_MANIFESTO.md) | **본 프로젝트의 취지·원칙·GitHub 운영 양식 — 단일 진실원** |
| [`ARCHITECTURE_RULES.md`](docs/ARCHITECTURE_RULES.md) | 개발철학 12개 규칙 (R0~R12) |
| [`VERSION_LOCK.md`](docs/VERSION_LOCK.md) | 버전 락 + 디바이스 동기화 |
| [`SETUP.md`](docs/SETUP.md) | 처음부터 세팅 가이드 |
| [`CONCEPT.md`](CONCEPT.md) | 시스템 개념 단일 진실원 |
| [`CHANGES.md`](docs/CHANGES.md) | 결함 분석 및 수정 보고서 |
| [`CODE_COMMENTS_INDEX.md`](docs/CODE_COMMENTS_INDEX.md) | 코드 주석 ↔ 외부 ID 매핑 |
| [`DESIGN_INTENT_VS_DEFECTS.md`](docs/DESIGN_INTENT_VS_DEFECTS.md) | 의도/결함 분류 |
| [`REFACTORING_LOG.md`](docs/REFACTORING_LOG.md) | 라운드별 수정 이력 |
| [`REFACTORING_PROPOSAL.md`](docs/REFACTORING_PROPOSAL.md) | 향후 작업 제안 |
| [`AUDIT_R3_RESPONSE.md`](docs/AUDIT_R3_RESPONSE.md), [`AUDIT_R4_RESPONSE.md`](docs/AUDIT_R4_RESPONSE.md), [`AUDIT_RECONCILIATION.md`](docs/AUDIT_RECONCILIATION.md) | 외부 감사 라운드별 대응 |

---

## 📝 라이선스

MIT License. 상세: [LICENSE](LICENSE)

## 👤 저자

**rbs0124** — 학부 졸업작품 / Capstone

## 🙏 Acknowledgements

- Kaggle "Job Description Dataset" (Ravindra Singh Rana)
- Neo4j Graph Data Science Library
- PyTorch Geometric 팀
- Sentence-Transformers (UKPLab)
- 외부 감사를 도와준 분들 (R2~R4 라운드)
