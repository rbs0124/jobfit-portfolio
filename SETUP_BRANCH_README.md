# ⚠️ 임시 세팅 동기화 브랜치 (setup-sync-temp)

이 브랜치는 **새 데스크탑으로 프로젝트를 옮기는 과정**에서, 평소엔 `.gitignore`로
제외되는 산출물까지 한 번에 받아갈 수 있도록 **임시로 gitignore 범위를 완화**해서
현재 디스크 상태를 통째로 올려둔 브랜치입니다.

**새 데스크탑 세팅이 끝나고 정상 동작 확인되면 이 브랜치는 삭제하세요.**
(`git branch -d setup-sync-temp` 로컬, `git push origin --delete setup-sync-temp` 원격)

## 이 브랜치에 평소와 다르게 포함된 것

| 경로 | 평소 | 이 브랜치 | 이유 |
|---|---|---|---|
| `data/processed/*` (jobs_phase1.pkl 등) | 제외 | **포함** | Phase1 재실행 생략 가능하게 |
| `data/real_pool/*` | 제외 | **포함** | 크롤링 결과 재수집 생략 |
| `models/weights.pt`, `node_id_map.pkl`, `skill_embeddings_trained.npy` | 제외 | **포함** | Phase4 재학습 일부 생략 가능 |
| `data/raw/archive/naukri_data_scientist.csv` (23MB) | 제외 | **포함** | 크기가 작아서 바로 포함 가능 |

## 여전히 빠져 있는 것 (반드시 수동으로 챙겨야 함)

GitHub는 **100MB 넘는 파일을 거부**합니다. 아래 3개는 이 브랜치로도 못 가져갑니다.

| 파일 | 크기 | 어떻게 옮길지 |
|---|---|---|
| `data/raw/job_descriptions.csv` | 1.7GB | Kaggle에서 재다운로드: https://www.kaggle.com/datasets/ravindrasinghrana/job-description-dataset |
| `data/raw/archive/naukri_software_engineer.csv` | 134MB | USB/클라우드 드라이브 등으로 직접 복사 |
| `models/embeddings.npy` | 122MB | USB/클라우드로 복사하거나, 새 데스크탑에서 Phase4 재실행으로 재생성 |

그리고 `.env`는 **보안상 이 브랜치에도 절대 포함 안 했습니다.** 새 데스크탑에서
`.env.example`을 복사해서 `.env`로 만들고, NEO4J_PASSWORD / POSTGRES_URL /
SECRET_KEY / GEMINI_API_KEY 값을 직접 채워 넣으세요.

## 새 데스크탑에서 받는 법

```
git clone https://github.com/rbs0124/jobfit.git
cd jobfit
git checkout setup-sync-temp
cp .env.example .env    # 그 다음 .env 값 채우기
```

이후 `.venv` 생성 + `pip install -r requirements.txt` + 위 3개 파일 수동 확보까지
끝나면 Phase2부터 이어서 진행 가능합니다(Phase1 산출물은 이미 포함돼 있으므로).
