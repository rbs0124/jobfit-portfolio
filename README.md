# JobFit

그래프 기반 채용 매칭 시스템 (Neo4j + GraphSAGE GNN + SBERT + FastAPI). 학부 졸업작품 / 캡스톤.

이 `main` 브랜치는 안내용으로 비워둔 상태다. 실제 코드와 상세 문서는 버전 브랜치/태그에 있다.

## 현재 버전

| 위치 | 내용 |
|------|------|
| 브랜치 `phase/v0.1-prealpha-defects` | 학습 이전 초기 코드 + 발견된 결함/개선안 정리 (현재 최신) |
| 태그 `v0.1.0-prealpha` | 위 시점 스냅샷 |

```bash
git clone https://github.com/rbs0124/jobfit.git
cd jobfit
git checkout phase/v0.1-prealpha-defects   # 코드 + 상세 README
```

진행 상황·결함·계획 등 상세 내용은 해당 브랜치의 README 참조.

**최신 진행 정리 (트러블슈팅 · 모델 개선 · 추가사항):** [`docs/PROGRESS_SUMMARY_20261027.md`](docs/PROGRESS_SUMMARY_20261027.md)

## 병합 데이터 받기

`data/processed_merged_v3/`(채용공고 약 6만 건, `jobs_phase1.pkl` 130MB)는 GitHub 100MB 제한 때문에 git에 포함하지 않고 Release [`data-v3`](https://github.com/rbs0124/jobfit/releases/tag/data-v3)로 배포한다. 저장소 접근 권한(Collaborator)이 필요하다.

```bash
git clone -b test_ver1 https://github.com/rbs0124/jobfit.git
cd jobfit
gh auth login                                        # 최초 1회
gh release download data-v3 -D data/processed_merged_v3
```

`gh`가 없으면 위 Release 페이지에서 파일 6개를 받아 `data/processed_merged_v3/`에 넣으면 된다.

## 라이선스

MIT — [LICENSE](LICENSE)
