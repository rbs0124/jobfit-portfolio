# JobFit 시각화 (독립 폴더)

프로젝트 `src/`, API, DB 스키마는 **수정하지 않습니다.**  
Neo4j를 **읽기 전용**으로 조회해 발표용 방사형 계층(Sunburst) 차트를 만듭니다.

## 구조

```
JobFit (중심)
  └── 직군(Backend, Frontend, …)  또는  기업(Company)
        └── 공고 (제목 + 회사)
              └── 스킬
```

## 사전 준비

1. Neo4j 실행 중 (`docker compose up -d`)
2. 상위 폴더 `.env`에 `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` 설정
3. 그래프에 `Job-[:REQUIRES]->Skill` 데이터 존재 (Phase2 또는 데모 시드)

## 설치

```cmd
cd c:\Users\rbs01\Desktop\ne4j_cursor
pip install -r visualization\requirements.txt
```

## 실행

**기본 — 직군 → 공고 → 스킬 (발표 추천)**

```cmd
python visualization\generate_sunburst.py
```

**Neo4j가 꺼져 있을 때 (Phase1 pkl만 사용)**

```cmd
python visualization\generate_sunburst.py --offline
```

**기업 → 공고 → 스킬**

```cmd
python visualization\generate_sunburst.py --mode company
```

**PNG까지 저장 (PPT 삽입용, 1400×1400)**

```cmd
python visualization\generate_sunburst.py --png
python visualization\generate_sunburst.py --mode category --png
```

## 출력

| 파일 | 설명 |
|------|------|
| `visualization/output/sunburst_category.html` | 인터랙티브 (확대·호버) |
| `visualization/output/sunburst_category.png` | `--png` 시 생성 |
| `visualization/output/sunburst_company.html` | `--mode company` |

브라우저에서 HTML을 열어 캡처해도 됩니다.

## Neo4j 수동 확인 쿼리

```cypher
MATCH (j:Job)-[:REQUIRES]->(s:Skill)
RETURN count(*) AS rows
```

0이면 시드/Phase2 적재 후 다시 실행하세요.

---

## 노드·엣지 그래프 (Sunburst와 동일 계층)

```cmd
python visualization\generate_hierarchy_graph.py
python visualization\generate_hierarchy_graph.py --offline
```

### 출력

| 파일 | 설명 |
|------|------|
| `hierarchy_graph_nodes.json` | 노드 목록 |
| `hierarchy_graph_edges.json` | 엣지 목록 |
| `hierarchy_graph.json` | `{ "nodes", "edges" }` 통합 |
| `hierarchy_graph.html` | vis-network 계층 레이아웃 (발표용) |

### 계층 구조

```
root:jobfit
  --HAS_CATEGORY--> category:Backend
        --HAS_JOB--> job:{job_id}
              --REQUIRES--> skill:Python
```

스킬 노드는 **이름 기준 1개**로 묶고, 공고마다 `REQUIRES` 엣지가 붙습니다.

---

## 방사형 노드·엣지 (JobFit → 회사 → 직무 → 스택)

**전체 데이터(노드 100만+)** 는 브라우저 HTML이 멈춥니다. **Gephi / Cytoscape** 로 여세요.

```cmd
python visualization\generate_radial_graph.py
python visualization\export_radial_graph.py --from-tree visualization/output/radial_graph_tree.json
```

| 파일 | 설명 |
|------|------|
| `radial_graph_tree.json` | 전체 계층 JSON |
| `radial_graph_nodes.csv` / `radial_graph_edges.csv` | Gephi·Cytoscape용 (`.gz` 가능) |
| `radial_graph.gexf` | Gephi 한 번에 열기 |
| `RADIAL_VIEW_GEPHI.md` | Gephi 레이아웃·메모리 안내 |
| `radial_graph.html` | `--html` + 소량 데이터만 (미리보기) |

```cmd
python visualization\generate_radial_graph.py --html --max-jobs 80
python visualization\export_radial_graph.py --no-gzip --shard-companies
```

- `hierarchy_graph.html` = 위→아래 계층 (vis-network)
- `radial_graph` + **Gephi** = **원형 방사형** (참고 이미지와 유사, 대용량 가능)
- `sunburst_category.html` = 면적 차트 (슬라이스)
