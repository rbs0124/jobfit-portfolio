# 데이터셋 교체 가이드

새 채용 데이터로 바꿀 때 **코드 수정 없이** 아래 두 파일만 맞추면 됩니다.

## 1. `config/paths.json`

```json
"raw_data_path": "data/raw/내파일.xlsx"
```

또는 `.env`:

```
JOBFIT_RAW_DATA_PATH=data/raw/내파일.csv
```

## 2. `config/dataset_schema.json`

`columns` 각 항목의 `source` 배열에 **실제 파일 컬럼명**을 넣습니다.

| 내부 컬럼 (고정) | 의미 | Kaggle 예시 |
|------------------|------|-------------|
| job_id | 공고 ID | Job Id |
| job_title | 제목 | Job Title |
| role | 직무 | Role |
| skills | 스킬 원문 | skills |
| company | 회사명 | Company |

`required: true` 인 컬럼은 반드시 매핑되어야 Phase1이 실행됩니다.

## 3. 실행 순서

```bash
python run_phase1.py
python run_phase2.py
python run_phase3.py
python run_phase2prime.py   # PREREQUISITE (GEMINI_API_KEY)
python run_phase4.py
python run_server.py --reload
```

## 4. 지원 파일 형식

- `.xlsx`, `.xls`, `.csv`
