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

_get_normalizer = get_skill_normalizer


# ── 핵심 로직 ─────────────────────────────────────────────────────────────────

def _build_roadmap(
    job_id_key: str,
    user_skills: list[str],
    target_job_id: str | None,
    gap_skill_names: list[str] | None,
    neo4j_uri: str,
    neo4j_auth: tuple,
) -> None:
    """BackgroundTask: 로드맵 생성 후 _jobs 갱신."""
    from src.api.deps import get_neo4j_driver
    driver = get_neo4j_driver()

    try:
        with driver.session() as session:
            # 1. Gap 스킬 조회
            result = None
            if gap_skill_names is not None:  # v0.2: 빈 리스트(=부족 스킬 없음)를 '미지정'으로 오인하던 문제
                gap_skills = list(gap_skill_names)[:20]
            elif target_job_id:
                result = session.run(
                    """
                    MATCH (j:Job {job_id: $jid})-[:REQUIRES|PREFERS]->(s:Skill)
                    WHERE NOT s.name IN $user_skills
                    RETURN s.name AS skill, s.importance_score AS importance
                    ORDER BY importance DESC
                    """,
                    jid=target_job_id, user_skills=user_skills,
                )
            else:
                # 유저 스킬 기반 상위 Gap (전체 그래프에서 중요도 높은 미보유 스킬)
                result = session.run(
                    """
                    MATCH (s:Skill)
                    WHERE NOT s.name IN $user_skills
                    RETURN s.name AS skill, s.importance_score AS importance
                    ORDER BY importance DESC
                    LIMIT 20
                    """,
                    user_skills=user_skills,
                )
            if result is not None:
                gap_skills = [r["skill"] for r in result]

            if not gap_skills:
                _jobs[job_id_key] = {
                    "status": "done",
                    "result": {"steps": [], "explanation": "이미 모든 스킬을 보유하고 있습니다.", "gap_skills": []},
                }
                return

            # 2. Gap 스킬 서브그래프의 PREREQUISITE 엣지 조회
            prereq_result = session.run(
                """
                MATCH (a:Skill)-[r:PREREQUISITE]->(b:Skill)
                WHERE a.name IN $gap AND b.name IN $gap
                AND (r.parallel IS NULL OR r.parallel = false)
                RETURN a.name AS src, b.name AS dst,
                       r.confidence AS confidence, r.source AS source
                """,
                gap=gap_skills,
            )
            edges = [(r["src"], r["dst"]) for r in prereq_result]

        # 3. 위상 정렬 (사이클 제외됨 — parallel:true는 이미 필터링)
        G = nx.DiGraph()
        G.add_nodes_from(gap_skills)
        G.add_edges_from(edges)

        try:
            ordered = list(nx.topological_sort(G))
        except nx.NetworkXUnfeasible:
            # 사이클 발생 시 DFS 순서 fallback
            ordered = list(nx.dfs_preorder_nodes(G))

        # 4. LLM(NVIDIA API) — 순서 설명 생성
        steps = []
        for i, skill in enumerate(ordered, 1):
            preds = list(G.predecessors(skill))
            steps.append({
                "step": i,
                "skill": skill,
                "prerequisites": preds,
            })

        explanation = _generate_explanation(ordered, user_skills, target_job_id, steps)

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


def _generate_explanation(
    ordered_skills: list[str],
    user_skills: list[str],
    job_id: str | None,
    steps: list[dict],
) -> str:
    """LLM 설명: 그래프 선행 관계를 반영한 학습 코멘트. 2026-11-12 Gemini → NVIDIA API Catalog(OpenAI 호환).
    무료 API라 응답이 14~50초 걸려 제한 시간을 NVIDIA_TIMEOUT(기본 45초)으로 둔다. 실패·시간 초과 시 규칙 기반 문장."""
    import os
    import json
    import urllib.request
    import concurrent.futures

    api_key = os.getenv("NVIDIA_API_KEY", "")
    timeout = float(os.getenv("NVIDIA_TIMEOUT", "45"))
    if not api_key:
        return _fallback_explanation(ordered_skills, user_skills, steps)

    chain_lines = []
    for st in steps[:12]:
        skill = st.get("skill", "")
        pre = st.get("prerequisites") or []
        if pre:
            chain_lines.append(f"- {skill} ← 선행: {', '.join(pre)}")
        else:
            chain_lines.append(f"- {skill} ← 선행 없음(로드맵 상 첫 관문)")
    chain_block = "\n".join(chain_lines) if chain_lines else "(단계 없음)"

    user_list = ", ".join(user_skills[:14]) or "(입력 없음)"
    target = f"특정 채용 공고(job_id={job_id})에 맞춘 보완" if job_id else "보유 스킬 바깥의 고중요도 갭을 줄이는 방향"

    prompt = f"""당신은 시니어 소프트웨어 엔지니어 출신 커리어 멘토입니다. 템플릿 문장(예: "체계적으로", "성공적인", "매우 중요합니다")을 쓰지 마세요.

[사용자가 이미 갖고 있는 스킬]
{user_list}

[그래프의 PREREQUISITE 관계를 반영해 위상 정렬한 학습 단계 — 실제 순서]
{chain_block}
(주의: 이 선행 관계는 채용 공고에서 기술이 함께 요구되는 통계로 추정한 것이라, 실제 학습 의존성과 다를 수 있습니다.
예를 들어 서로 다른 언어·플랫폼 사이의 선행 관계(Java → Node.js 등)는 "공고에서 자주 함께 요구된다"는 뜻일 뿐입니다.)

[맥락]
{target}

아래 형식을 지켜 한국어로만 작성하세요. 추상적인 격려 한마디로 끝내지 마세요.

1) 순서 요약: 이 체인이 한 줄로 어떤 의미인지 (1~2문장, 구체적 용어 사용)
2) 왜 이 순서인가: 선행 관계를 언급하며 2~4문장. 실제로 기술적 의존성이 분명한 관계(예: Java → Spring Boot)만 이유를 설명하세요.
   선행 관계가 어색하면 이유를 지어내지 말고, "공고에서 함께 요구되는 경우가 많아 앞에 놓였다"고만 쓰거나 언급하지 마세요.
3) 학습 방법: 앞에서 3개 이내 스킬만 골라, 각각 "무엇을 만들/풀 문제로 연습하면 되는지" 한 줄씩
4) 사용자 스킬과 연결: 보유 스킬 중 1~2개를 직접 이름 붙여 "이번 로드맵의 어디와 맞물리는지" 1~2문장
5) 주의점: 흔한 착오나 시간 낭비 포인트 1문장

전체 9~14문장 분량. 목록 기호는 필요할 때만 쓰고, 같은 문장 패턴을 반복하지 마세요."""

    def _call():
        body = {
            "model": os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"),
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 900,
            "chat_template_kwargs": {"thinking": False, "enable_thinking": False},  # 추론 끔 (모델마다 키 이름이 달라 둘 다)
        }
        req = urllib.request.Request(
            "https://integrate.api.nvidia.com/v1/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text = json.loads(r.read())["choices"][0]["message"]["content"]
        # 화면은 일반 텍스트(pre-wrap)라 마크다운 굵게·제목 기호는 뗀다
        return re.sub(r"\*\*|^#+\s*", "", text, flags=re.M).strip()

    # `with` 블록은 빠져나갈 때 shutdown(wait=True)로 호출 완료까지 기다려 타임아웃이 무력화됨
    # → 직접 만들고 wait=False로 닫아, 제한 시간이 지나면 응답을 버리고 fallback으로 진행
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return ex.submit(_call).result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        logger.warning(f"LLM 설명 시간 초과 ({timeout:.0f}s) — fallback 사용")
        return _fallback_explanation(ordered_skills, user_skills, steps)
    except Exception as e:
        logger.warning(f"LLM 설명 생성 실패 (fallback 사용): {type(e).__name__}")
        return _fallback_explanation(ordered_skills, user_skills, steps)
    finally:
        ex.shutdown(wait=False)


def _fallback_explanation(ordered_skills: list[str], user_skills: list[str], steps: list[dict]) -> str:
    if not ordered_skills:
        return "학습할 스킬이 없습니다."
    user_pick = [s for s in user_skills[:3] if s]
    lines = []
    chain_preview = " → ".join(ordered_skills[:8])
    if len(ordered_skills) > 8:
        chain_preview += f" … (총 {len(ordered_skills)}개)"
    lines.append(
        f"위상 정렬된 학습 줄기는 대략 「{chain_preview}」입니다. "
        "선행 화살표가 가리키는 노드를 건너뛰면 뒤쪽 항목을 배울 때 오류 메시지·개념 공백에서 자주 막힙니다."
    )
    if user_pick:
        lines.append(
            f"지금 보유한 {', '.join(user_pick)}와 겹치는 구간은 실전 프로젝트에 바로 꽂아 검증하고, "
            "로드맵에서 이름이 새로 나온 항목은 공식 문서·짧은 미니 프로젝트로 '이름–개념–출력'을 맞추는 데 시간을 쓰는 편이 안전합니다."
        )
    else:
        lines.append(
            "아직 입력된 보유 스킬이 없어 로드맵은 순수 갭 기준입니다. 각 노드를 '읽기 + 작은 과제' 단위로 끊어 진도를 재는 것을 권합니다."
        )
    # 선행 한 줄: 첫 스텝에 선수가 있는 경우
    for st in steps[:2]:
        pre = st.get("prerequisites") or []
        if pre and st.get("skill"):
            lines.append(f"{st['skill']} 직전에는 {', '.join(pre)}의 실행 맥락을 손으로 익숙해지는 것이 선행 조건에 가깝습니다.")
            break
    return " ".join(lines)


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

    task_id = str(uuid.uuid4())
    _jobs[task_id] = {"status": "pending"}

    background_tasks.add_task(
        _build_roadmap,
        task_id,
        canonical,
        req.job_id,
        gap,
        None,
        None,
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
