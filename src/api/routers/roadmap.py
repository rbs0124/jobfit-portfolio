"""
기능 3: 커리어 로드맵 (비동기)
- POST /roadmap/start        : 로드맵 생성 시작 → job_id 반환
- GET  /roadmap/status/{job_id} : 폴링 → status / result
"""

import logging
import re
import os
import uuid
from typing import Annotated

import networkx as nx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from src.api.deps import get_skill_normalizer, neo4j_session  # L2: 공유 캐시
from src.api.routers.trends import kr_category_skill_freq
from src.common.categories import validate_job_category
from src.common.roadmap_gap import cached_gap_stats

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/roadmap", tags=["roadmap"])

# ── 인메모리 작업 상태 저장소 ─────────────────────────────────────────────────
# [A6-1 한계 — 미해결]
# 본 dict 는 프로세스 로컬. 다음 두 시나리오에서 데이터 손실/오류 발생:
#   1) uvicorn 재시작 → 진행 중 task 모두 소실
#   2) uvicorn --workers N (N>1) → task_id 가 생성된 worker 에만 존재.
#      polling 요청이 다른 worker 로 라우팅되면 404
# 운영 환경에서는 Celery + Redis 백엔드로 이관 필요 (REFACTORING_PROPOSAL Step 4).
# 졸업작품 데모 환경에서는 `uvicorn --workers 1` 로 단일 워커 실행 권장.
_jobs: dict[str, dict] = {}
_created: dict[str, float] = {}
TASK_TTL = 3600   # 2026-11-20: 만든 지 1시간 지난 작업은 새 작업을 만들 때 지움 (이전: 서버를 끌 때까지 계속 쌓임)


def new_task() -> str:
    """로드맵 작업 등록 (직군 로드맵·기업 분석 공용). 오래된 작업을 먼저 정리한다."""
    import time
    now = time.time()
    for tid in [t for t, c in _created.items() if now - c > TASK_TTL]:
        _jobs.pop(tid, None)
        _created.pop(tid, None)
    tid = str(uuid.uuid4())
    _jobs[tid], _created[tid] = {"status": "pending"}, now
    return tid

_get_normalizer = get_skill_normalizer


# ── 핵심 로직 ─────────────────────────────────────────────────────────────────

def _build_roadmap(
    job_id_key: str,
    user_skills: list[str],
    target_job_id: str | None,
    gap_skill_names: list[str] | None,
    neo4j_uri: str,
    neo4j_auth: tuple,
    order_basis: str = "국내 공고에 많이 나오는 순서",
) -> None:
    """BackgroundTask: 로드맵 생성 후 _jobs 갱신.
    order_basis: gap 목록을 어떤 기준으로 정렬했는지 — 설명 '왜 이 순서인가'에 그대로 씀 (호출 경로마다 다름)."""
    from src.api.deps import get_neo4j_driver
    driver = get_neo4j_driver()

    try:
        with driver.session() as session:
            # 1. Gap 스킬 조회
            # 2026-11-20: 공고 지정·직군 미지정 경로도 국내 공고 등장 수 순 (이전: 해외 6만 건 기준 importance_score →
            # Agile·C#·Angular 가 위로). 화면은 직군 지정(start_roadmap)·기업(gap 목록 전달) 경로만 쓴다.
            owned = set(user_skills)
            if gap_skill_names is not None:  # v0.2: 빈 리스트(=부족 스킬 없음)를 '미지정'으로 오인하던 문제
                gap_skills = list(gap_skill_names)[:20]
            elif target_job_id:
                st = cached_gap_stats(session, rels="REQUIRES|PREFERS")
                names = [r["skill"] for r in session.run(
                    "MATCH (j:Job {job_id: $jid})-[:REQUIRES|PREFERS]->(s:Skill) RETURN s.name AS skill", jid=target_job_id)]
                gap_skills = sorted((s for s in set(names) if s not in owned),
                                    key=lambda s: (-st.all_count.get(s, 0), s))[:20]
            else:
                st = cached_gap_stats(session)
                gap_skills = [s for s in sorted(st.all_count, key=lambda s: (-st.all_count[s], s)) if s not in owned][:20]

            if not gap_skills:
                _jobs[job_id_key] = {
                    "status": "done",
                    "result": {"steps": [], "explanation": "이미 모든 스킬을 보유하고 있습니다.", "gap_skills": []},
                }
                return

        # 2. 선수 관계 — 2026-11-19: Neo4j PREREQUISITE(공고 동시출현 통계, 흔한 기술이 늘 앞에 옴) 대신
        #    로드맵 전용 config/roadmap_prereq.csv (언어→프레임워크·개념→도구, 사람이 정리 + Wikidata 대조).
        #    GNN 학습용 PREREQUISITE 는 그대로. docs/ROADMAP_PLAN_20261119.md 2절
        gap_set = set(gap_skills)
        edge_info = {(a, b): v for (a, b), v in _roadmap_prereq().items() if a in gap_set and b in gap_set}

        # 3. 선행 관계로 이어진 기술을 묶음(최대 GROUP_MAX개)으로 → 묶음 단위 위상 정렬 — CSV 는 사이클 없음(테스트)
        G = nx.DiGraph()
        G.add_nodes_from(gap_skills)
        G.add_edges_from(edge_info)
        groups = _group_order(gap_skills, list(edge_info))
        ordered = [s for g in groups for s in g]
        group_of = {s: gi for gi, g in enumerate(groups, 1) for s in g}

        # 4. LLM(NVIDIA API) — 순서 설명 생성
        steps = []
        for i, skill in enumerate(ordered, 1):
            preds = list(G.predecessors(skill))
            steps.append({
                "step": i,
                "skill": skill,
                "prerequisites": preds,
                "group": group_of[skill],  # 같은 번호 = 이어서 배우는 묶음
            })

        explanation = _generate_explanation(ordered, user_skills, target_job_id, steps, edge_info, order_basis)

        _jobs[job_id_key] = {
            "status": "done",
            "result": {
                "gap_skills": gap_skills,
                "steps": steps,
                "explanation": explanation,
            },
        }

    except Exception as e:
        logger.error(f"로드맵 생성 오류: {e}")
        _jobs[job_id_key] = {"status": "error", "error": str(e)}


GROUP_MAX = 4  # 한 묶음 최대 기술 수. 관계를 끝까지 이으면 Linux·Git·SQL 을 거쳐 36개가 한 덩어리가 됨


def _group_order(gap_skills: list[str], edges: list[tuple[str, str]], cap: int = GROUP_MAX) -> list[list[str]]:
    """2026-11-21: 선행 관계로 바로 이어진 기술을 최대 cap개 묶음으로 → 묶음 순서대로 [[기술, ...], ...].
    묶음 안은 선행 먼저(같으면 목록 순), 묶음끼리는 가장 많이 요구되는 구성원의 목록 순서. 이전: 기술 단위 위상 정렬이라
    Python(2단계)과 FastAPI(13단계)처럼 선행·후행이 멀리 떨어짐. 묶음 사이에 사이클이 생기는 합치기는 건너뛰어
    선행 관계는 묶음 단위로도 지켜진다."""
    pos = {s: i for i, s in enumerate(gap_skills)}
    gid = dict(pos)

    def quotient(g):
        q = nx.DiGraph()
        q.add_nodes_from(set(g.values()))
        q.add_edges_from((g[a], g[b]) for a, b in edges if g[a] != g[b])
        return q

    # 많이 요구되는 후행 기술의 관계부터 묶음 (허브 선행 기술의 자리가 앞쪽 후행에게 먼저 감)
    for a, b in sorted(edges, key=lambda e: (pos[e[1]], pos[e[0]])):
        ga, gb = gid[a], gid[b]
        if ga == gb or sum(v in (ga, gb) for v in gid.values()) > cap:
            continue
        trial = {s: (ga if v == gb else v) for s, v in gid.items()}
        if nx.is_directed_acyclic_graph(quotient(trial)):
            gid = trial

    members: dict[int, list[str]] = {}
    for s in gap_skills:
        members.setdefault(gid[s], []).append(s)
    inner = nx.DiGraph(edges)
    out = []
    for g in nx.lexicographical_topological_sort(quotient(gid), key=lambda g: min(pos[s] for s in members[g])):
        sub = nx.DiGraph()
        sub.add_nodes_from(members[g])
        sub.add_edges_from(e for e in inner.subgraph(members[g]).edges)
        out.append(list(nx.lexicographical_topological_sort(sub, key=pos.get)))
    return out


def _generate_explanation(
    ordered_skills: list[str],
    user_skills: list[str],
    job_id: str | None,
    steps: list[dict],
    edge_info: dict | None = None,
    order_basis: str = "그 직군 공고에서 많이 요구되는 순서",
) -> str:
    """로드맵 설명 = 규칙 문장(순서 요약·왜 이 순서인가) + LLM 학습 팁(학습 방법·보유 스킬 연결·주의점).
    2026-11-12: 순서의 근거는 LLM이 지어내지 않도록 그래프 통계로 쓴다. LLM은 NVIDIA API Catalog(OpenAI 호환),
    temperature 0 + 고정 seed(NVIDIA_SEED, 기본 1112 — 평가 seed 42·1·2와 별개)로 같은 입력이면 거의 같은 문장.
    응답이 14~50초 걸려 제한 시간 NVIDIA_TIMEOUT(기본 45초). 키 없음·실패·시간 초과면 학습 팁도 규칙 문장."""
    if not ordered_skills:
        return "학습할 스킬이 없습니다."
    return _order_reason(ordered_skills, steps, edge_info or {}, order_basis) + "\n\n" + (
        _llm_tips(ordered_skills, user_skills, job_id) or _fallback_tips(ordered_skills, user_skills))


_PREREQ_CACHE: dict[tuple[str, str], tuple[str, str]] = {}


def _roadmap_prereq() -> dict[tuple[str, str], tuple[str, str]]:
    """config/roadmap_prereq.csv → {(앞, 뒤): (이유, 출처)}. 처음 한 번 읽음."""
    if not _PREREQ_CACHE:
        import csv
        from src.common.project_config import PROJECT_ROOT
        with open(PROJECT_ROOT / "config" / "roadmap_prereq.csv", encoding="utf-8") as f:
            _PREREQ_CACHE.update({(r["before"], r["after"]): (r["reason"], r["source"]) for r in csv.DictReader(f)})
    return _PREREQ_CACHE


def _order_reason(ordered_skills: list[str], steps: list[dict], edge_info: dict,
                  order_basis: str = "그 직군 공고에서 많이 요구되는 순서") -> str:
    """순서 요약·왜 이 순서인가 규칙 문장. 선행 관계마다 관계 목록의 이유를 적는다."""
    chain = " → ".join(ordered_skills[:8]) + (" …" if len(ordered_skills) > 8 else "")
    lines = ["순서 요약", f"{chain} (총 {len(ordered_skills)}개, 이미 가진 스킬은 제외)", "", "왜 이 순서인가",
             "선행 관계는 기술 사이의 의존(언어 → 그 언어의 프레임워크, 개념 → 그 개념의 도구 등)을 정리한 목록으로 정했습니다. "
             f"선행 관계로 바로 이어진 기술은 한 묶음(최대 {GROUP_MAX}개)으로 붙여 이어서 배우게 했고, "
             f"관계 목록에 선후가 정리되지 않은 기술은 {order_basis}로 두었습니다."]
    reasons = []
    for st in steps:
        skill, pre = st.get("skill"), st.get("prerequisites") or []
        for p in pre:
            why = (edge_info.get((p, skill)) or ("", ""))[0]
            reasons.append(f"- {skill}: {p} 다음" + (f" ({why})" if why else ""))
    lines += reasons[:6] or [f"- 이번 기술들 사이에는 관계 목록에 정리된 선행 관계가 없어 {order_basis}를 따랐습니다."]
    return "\n".join(lines)


def _llm_tips(ordered_skills: list[str], user_skills: list[str], job_id: str | None) -> str | None:
    """학습 팁(학습 방법·보유 스킬과 연결·주의점) — LLM. 실패·시간 초과·키 없음이면 None."""
    import os
    import json
    import urllib.request
    import concurrent.futures

    # 2026-11-23: LLM_API_KEY 가 있으면 그 주소·모델(시연용 유료 선충전, 기본 OpenRouter의 같은 Nemotron), 없으면 NVIDIA 무료 API
    paid = bool(os.getenv("LLM_API_KEY"))
    api_key = os.getenv("LLM_API_KEY") or os.getenv("NVIDIA_API_KEY", "")
    if not api_key:
        return None
    url = os.getenv("LLM_BASE_URL", "https://openrouter.ai/api/v1/chat/completions") if paid \
        else "https://integrate.api.nvidia.com/v1/chat/completions"
    model = os.getenv("LLM_MODEL", "nvidia/nemotron-3.5-lightning") if paid \
        else os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")
    timeout = float(os.getenv("NVIDIA_TIMEOUT", "45"))
    user_list = ", ".join(user_skills[:14]) or "(입력 없음)"
    target = f"특정 채용 공고(job_id={job_id})에 맞춘 보완" if job_id else "보유 스킬 바깥의 부족 기술을 줄이는 방향"
    prompt = f"""당신은 시니어 소프트웨어 엔지니어 출신 커리어 멘토입니다. 템플릿 문장(예: "체계적으로", "성공적인", "매우 중요합니다")을 쓰지 마세요.

[사용자가 이미 갖고 있는 스킬]
{user_list}

[학습 순서 (이미 정해짐)]
{" → ".join(ordered_skills[:12])}

[맥락]
{target}

아래 세 항목만 한국어로 작성하세요. 학습 순서나 선행 관계의 이유는 이미 따로 설명했으므로 쓰지 마세요.
각 항목은 제목("학습 방법", "보유 스킬과 연결", "주의점")만 한 줄에 쓰고 다음 줄부터 내용을 쓰세요. 번호와 마크다운 기호는 쓰지 마세요.

학습 방법: 순서 앞쪽 3개 이내 스킬만 골라, 각각 "무엇을 만들/풀 문제로 연습하면 되는지" 한 줄씩
보유 스킬과 연결: 보유 스킬 중 1~2개를 직접 이름 붙여, 새로 배울 스킬을 익힐 때 어떻게 활용할지 1~2문장
주의점: 흔한 착오나 시간 낭비 포인트 1문장

전체 5~8문장."""

    def _call():
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "seed": int(os.getenv("NVIDIA_SEED", "1112")),
            "max_tokens": 700,
            "chat_template_kwargs": {"thinking": False, "enable_thinking": False},  # 추론 끔 (모델마다 키 이름이 달라 둘 다)
        }
        if paid:
            body["reasoning"] = {"enabled": False}  # OpenRouter 식 추론 끔
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = json.loads(r.read())["choices"][0]["message"]["content"]
        # 화면은 일반 텍스트(pre-wrap)라 마크다운 굵게·제목 기호와, 규칙 문장과 겹치는 번호("1) ")는 뗀다
        return re.sub(r"^#*\s*\d\)\s*|^#+\s*|\*\*", "", text, flags=re.M).strip()

    # `with` 블록은 빠져나갈 때 shutdown(wait=True)로 호출 완료까지 기다려 타임아웃이 무력화됨
    # → 직접 만들고 wait=False로 닫아, 제한 시간이 지나면 응답을 버리고 규칙 문장으로 진행
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return ex.submit(_call).result(timeout=timeout) or None
    except concurrent.futures.TimeoutError:
        logger.warning(f"LLM 학습 팁 시간 초과 ({timeout:.0f}s) — 규칙 문장 사용")
    except Exception as e:
        logger.warning(f"LLM 학습 팁 생성 실패 (규칙 문장 사용): {type(e).__name__}")
    finally:
        ex.shutdown(wait=False)
    return None


def _fallback_tips(ordered_skills: list[str], user_skills: list[str]) -> str:
    """학습 팁 규칙 문장 (LLM 없을 때)."""
    first = ", ".join(ordered_skills[:3])
    user_pick = [s for s in user_skills[:3] if s]
    link = (f"지금 보유한 {', '.join(user_pick)}와 겹치는 구간은 실전 프로젝트에 바로 적용해 검증하세요."
            if user_pick else "아직 입력된 보유 스킬이 없어 로드맵은 부족 기술만으로 만들었습니다.")
    return "\n".join([
        "학습 방법", f"앞쪽의 {first}부터 공식 문서와 짧은 미니 프로젝트로 하나씩 익히세요.", "",
        "보유 스킬과 연결", link, "",
        "주의점", "여러 기술을 한꺼번에 시작하기보다 한 단계씩 '읽기 + 작은 과제'로 끊어 진도를 재는 편이 안전합니다.",
    ])


# ── 스키마 ───────────────────────────────────────────────────────────────────

class RoadmapRequest(BaseModel):
    skills: list[str]
    job_id: str | None = None  # 특정 공고 지정 시
    # 2026-11-10: 직군 지정 시 국내 해당 직군 공고에서 등장 비율이 높은 미보유 기술 20개로 로드맵
    # (미지정 시 기존처럼 전체 그래프 중요도 상위)
    category: str | None = None


# ── 엔드포인트 ───────────────────────────────────────────────────────────────

@router.post("/start")
def start_roadmap(
    req: RoadmapRequest,
    background_tasks: BackgroundTasks,
    neo4j=Depends(neo4j_session),
):
    # C10 수정: async def → def. 본문에서 동기 SkillNormalizer 호출.
    """기능 3: 커리어 로드맵 생성 시작. job_id를 반환하고 비동기 처리."""
    normalizer = _get_normalizer()
    canonical = normalizer.normalize_skill_list(req.skills)

    gap = None
    if req.category and not req.job_id:
        owned = set(canonical)
        rows = kr_category_skill_freq(neo4j, validate_job_category(req.category), 20 + len(owned))
        gap = [r["skill"] for r in rows if r["skill"] not in owned][:20]

    task_id = new_task()

    background_tasks.add_task(
        _build_roadmap,
        task_id,
        canonical,
        req.job_id,
        gap,
        None,
        None,
        # 직군 지정 = 그 직군 국내 공고 비율 순, 그 외(공고 지정·미지정) = 국내 공고 등장 수 순
        "그 직군 공고에서 많이 요구되는 순서" if gap is not None else "국내 공고에 많이 나오는 순서",
    )

    return {"task_id": task_id, "status": "pending"}


@router.get("/status/{task_id}")
def poll_roadmap(task_id: str):
    # C10 수정: async def → def. _jobs dict 조회는 동기 메모리 접근.
    """로드맵 생성 상태 폴링."""
    job = _jobs.get(task_id)
    if job is None:
        raise HTTPException(status_code=404, detail="task_id를 찾을 수 없습니다")
    return job
