"""
평가용 테스트케이스 30개
- Semantic (의미론적): 스킬 명칭이 달라도 의미 유사 공고를 찾아야 함
- Exact: 정확히 매칭되는 스킬을 보유한 공고
- Edge: Cold start / 희귀 스킬 / 혼합 직군

[A6-3 한계 — 자동 테스트 부재]
본 파일은 *수동 큐레이션* 된 케이스 30개. pytest 등 단위 테스트 인프라는 없다.
이유:
  - 졸업작품 규모에서 통합 테스트 작성 비용 > 데모 가치
  - Phase 1~4 실 학습 결과 의존도가 높아 정적 테스트만으로 모델 품질 검증 불가
운영 환경 도입 시 추가 필요:
  - pytest + fixture (Neo4j testcontainer + 미니 데이터셋)
  - GitHub Actions CI 통합
  - 회귀 테스트 (학습 metric 임계 기반)

형식:
  {
    "id": str,
    "type": "semantic" | "exact" | "edge",
    "description": str,
    "user_skills": list[str],     # 유저가 입력하는 스킬
    "target_category": str,       # 기대 직군
    "relevant_skills": list[str], # 이 스킬을 요구하는 공고가 정답
    "notes": str
  }
"""

TEST_CASES = [
    # ── Exact 매칭 케이스 (10개) ────────────────────────────────────────────
    {
        "id": "exact_01",
        "type": "exact",
        "description": "Python + ML 풀스택 백엔드",
        "user_skills": ["Python", "Machine Learning", "SQL", "TensorFlow"],
        "target_category": "ML/AI",
        "relevant_skills": ["Python", "Machine Learning", "TensorFlow"],
        "notes": "명확한 ML/AI 포지션 매칭",
    },
    {
        "id": "exact_02",
        "type": "exact",
        "description": "React + TypeScript 프론트엔드",
        "user_skills": ["React", "TypeScript", "JavaScript", "CSS"],
        "target_category": "Frontend",
        "relevant_skills": ["React", "TypeScript", "JavaScript"],
        "notes": "Frontend 정확 매칭",
    },
    {
        "id": "exact_03",
        "type": "exact",
        "description": "Java Spring 백엔드",
        "user_skills": ["Java", "Spring Boot", "SQL", "REST API"],
        "target_category": "Backend",
        "relevant_skills": ["Java", "Spring Boot"],
        "notes": "Backend Java 스택",
    },
    {
        "id": "exact_04",
        "type": "exact",
        "description": "DevOps AWS + Docker",
        "user_skills": ["AWS", "Docker", "Kubernetes", "CI/CD"],
        "target_category": "DevOps",
        "relevant_skills": ["AWS", "Docker", "Kubernetes"],
        "notes": "DevOps 클라우드 스택",
    },
    {
        "id": "exact_05",
        "type": "exact",
        "description": "데이터 분석가 R + Tableau",
        "user_skills": ["R", "Tableau", "SQL", "Statistics"],
        "target_category": "Data",
        "relevant_skills": ["R", "Tableau", "SQL"],
        "notes": "Data Analyst 정확 매칭",
    },
    {
        "id": "exact_06",
        "type": "exact",
        "description": "iOS Swift 개발",
        "user_skills": ["Swift", "iOS", "Xcode", "UIKit"],
        "target_category": "Mobile",
        "relevant_skills": ["Swift", "iOS"],
        "notes": "Mobile iOS 스택",
    },
    {
        "id": "exact_07",
        "type": "exact",
        "description": "보안 침투 테스트",
        "user_skills": ["Penetration Testing", "Network Security", "Python"],
        "target_category": "Security",
        "relevant_skills": ["Penetration Testing", "Network Security"],
        "notes": "Security 포지션",
    },
    {
        "id": "exact_08",
        "type": "exact",
        "description": "데이터 엔지니어 Spark + Kafka",
        "user_skills": ["Apache Spark", "Kafka", "Python", "SQL"],
        "target_category": "Data",
        "relevant_skills": ["Apache Spark", "Kafka"],
        "notes": "Data Engineering 스택",
    },
    {
        "id": "exact_09",
        "type": "exact",
        "description": "Node.js 백엔드",
        "user_skills": ["Node.js", "JavaScript", "MongoDB", "REST API"],
        "target_category": "Backend",
        "relevant_skills": ["Node.js", "JavaScript", "MongoDB"],
        "notes": "JS 백엔드 스택",
    },
    {
        "id": "exact_10",
        "type": "exact",
        "description": "딥러닝 PyTorch",
        "user_skills": ["PyTorch", "Deep Learning", "Python", "Neural Networks"],
        "target_category": "ML/AI",
        "relevant_skills": ["PyTorch", "Deep Learning"],
        "notes": "DL 리서처/엔지니어",
    },

    # ── Semantic 케이스 (15개) ──────────────────────────────────────────────
    {
        "id": "sem_01",
        "type": "semantic",
        "description": "ML Framework 유사어 (TensorFlow ↔ PyTorch)",
        "user_skills": ["TensorFlow", "Python", "Deep Learning"],
        "target_category": "ML/AI",
        "relevant_skills": ["PyTorch", "Python", "Deep Learning"],
        "notes": "TF 보유자가 PyTorch 공고도 매칭되어야 함",
    },
    {
        "id": "sem_02",
        "type": "semantic",
        "description": "클라우드 유사어 (AWS ↔ GCP)",
        "user_skills": ["AWS", "Docker", "Python"],
        "target_category": "DevOps",
        "relevant_skills": ["GCP", "Docker", "Python"],
        "notes": "AWS 경험자가 GCP 공고도 매칭 기대",
    },
    {
        "id": "sem_03",
        "type": "semantic",
        "description": "DB 유사어 (PostgreSQL ↔ MySQL)",
        "user_skills": ["PostgreSQL", "Python", "SQL"],
        "target_category": "Backend",
        "relevant_skills": ["MySQL", "Python", "SQL"],
        "notes": "관계형 DB 경험 공통",
    },
    {
        "id": "sem_04",
        "type": "semantic",
        "description": "컨테이너 유사어 (Docker ↔ Kubernetes)",
        "user_skills": ["Docker", "Linux", "CI/CD"],
        "target_category": "DevOps",
        "relevant_skills": ["Kubernetes", "Linux", "CI/CD"],
        "notes": "컨테이너 오케스트레이션 연관성",
    },
    {
        "id": "sem_05",
        "type": "semantic",
        "description": "JS 프레임워크 (React ↔ Vue.js)",
        "user_skills": ["React", "JavaScript", "CSS"],
        "target_category": "Frontend",
        "relevant_skills": ["Vue.js", "JavaScript", "CSS"],
        "notes": "프론트엔드 프레임워크 유사",
    },
    {
        "id": "sem_06",
        "type": "semantic",
        "description": "모바일 크로스플랫폼 (Flutter ↔ React Native)",
        "user_skills": ["Flutter", "Dart", "Mobile"],
        "target_category": "Mobile",
        "relevant_skills": ["React Native", "JavaScript", "Mobile"],
        "notes": "크로스플랫폼 경험 전이",
    },
    {
        "id": "sem_07",
        "type": "semantic",
        "description": "빅데이터 (Hadoop ↔ Spark)",
        "user_skills": ["Hadoop", "Python", "SQL"],
        "target_category": "Data",
        "relevant_skills": ["Apache Spark", "Python", "SQL"],
        "notes": "빅데이터 처리 스택 유사성",
    },
    {
        "id": "sem_08",
        "type": "semantic",
        "description": "백엔드 언어 (Python ↔ Go)",
        "user_skills": ["Python", "REST API", "Docker"],
        "target_category": "Backend",
        "relevant_skills": ["Go", "REST API", "Docker"],
        "notes": "서버 개발 공통 역량",
    },
    {
        "id": "sem_09",
        "type": "semantic",
        "description": "NLP 전이 (BERT ↔ GPT)",
        "user_skills": ["BERT", "Python", "NLP"],
        "target_category": "ML/AI",
        "relevant_skills": ["GPT", "Python", "NLP"],
        "notes": "트랜스포머 계열 공통성",
    },
    {
        "id": "sem_10",
        "type": "semantic",
        "description": "시각화 도구 (Tableau ↔ Power BI)",
        "user_skills": ["Tableau", "SQL", "Excel"],
        "target_category": "Data",
        "relevant_skills": ["Power BI", "SQL", "Excel"],
        "notes": "데이터 시각화 역량 전이",
    },
    {
        "id": "sem_11",
        "type": "semantic",
        "description": "버전 관리 공통 (Git → 모든 직군)",
        "user_skills": ["Git", "Python", "Linux"],
        "target_category": None,  # 직군 무관
        "relevant_skills": ["Git"],
        "notes": "Git은 모든 직군에 공통 등장",
    },
    {
        "id": "sem_12",
        "type": "semantic",
        "description": "보안 유사어 (SSL/TLS ↔ Network Security)",
        "user_skills": ["SSL/TLS", "Python", "Linux"],
        "target_category": "Security",
        "relevant_skills": ["Network Security", "Linux"],
        "notes": "보안 도메인 전이",
    },
    {
        "id": "sem_13",
        "type": "semantic",
        "description": "ORM 유사어 (SQLAlchemy ↔ Hibernate)",
        "user_skills": ["SQLAlchemy", "Python", "PostgreSQL"],
        "target_category": "Backend",
        "relevant_skills": ["Hibernate", "Java", "MySQL"],
        "notes": "ORM 패턴 공통 이해",
    },
    {
        "id": "sem_14",
        "type": "semantic",
        "description": "CI/CD 도구 (Jenkins ↔ GitHub Actions)",
        "user_skills": ["Jenkins", "Docker", "Linux"],
        "target_category": "DevOps",
        "relevant_skills": ["GitHub Actions", "Docker", "Linux"],
        "notes": "자동화 파이프라인 역량",
    },
    {
        "id": "sem_15",
        "type": "semantic",
        "description": "모니터링 (Prometheus ↔ Datadog)",
        "user_skills": ["Prometheus", "Kubernetes", "Linux"],
        "target_category": "DevOps",
        "relevant_skills": ["Datadog", "Kubernetes", "Linux"],
        "notes": "관측 가능성 도구 유사",
    },

    # ── Edge 케이스 (5개) ─────────────────────────────────────────────────────
    {
        "id": "edge_01",
        "type": "edge",
        "description": "Cold Start (스킬 2개)",
        "user_skills": ["Python", "SQL"],
        "target_category": None,
        "relevant_skills": ["Python", "SQL"],
        "notes": "5개 미만 → Cold Start 폴백 동작 확인",
    },
    {
        "id": "edge_02",
        "type": "edge",
        "description": "희귀 스킬 (Rust + WASM)",
        "user_skills": ["Rust", "WebAssembly", "C++"],
        "target_category": "Backend",
        "relevant_skills": ["Rust", "C++"],
        "notes": "희귀 스킬 조합 처리",
    },
    {
        "id": "edge_03",
        "type": "edge",
        "description": "혼합 직군 스킬 (Full-stack)",
        "user_skills": ["React", "Node.js", "Python", "Docker", "SQL"],
        "target_category": None,
        "relevant_skills": ["React", "Node.js", "Python"],
        "notes": "여러 직군 스킬 보유 시 어느 직군으로 매칭되는지",
    },
    {
        "id": "edge_04",
        "type": "edge",
        "description": "빈 스킬 (0개)",
        "user_skills": [],
        "target_category": None,
        "relevant_skills": [],
        "notes": "스킬 없음 → 오류 없이 처리",
    },
    {
        "id": "edge_05",
        "type": "edge",
        "description": "알 수 없는 스킬 (신조어)",
        "user_skills": ["QuantumML", "NeuralDB", "Python"],
        "target_category": None,
        "relevant_skills": ["Python"],
        "notes": "미등록 스킬 → 정규화 후 known 스킬만 사용",
    },
]
