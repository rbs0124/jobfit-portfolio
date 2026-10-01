"""
JobFit FastAPI 메인 앱
"""

import logging
import os
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

load_dotenv()


def _cors_allow_origins() -> list[str]:
    """
    CORS_ORIGINS: 쉼표 구분 목록, 또는 * (전체 허용).
    기본: Vite 로컬 개발 서버.
    """
    raw = (os.getenv("CORS_ORIGINS") or "").strip()
    if raw == "*":
        return ["*"]
    if raw:
        return [x.strip() for x in raw.split(",") if x.strip()]
    return ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173", "http://127.0.0.1:4173"]


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("jobfit")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── 시작 시 ─────────────────────────────────────────────────────────
    logger.info("JobFit API 시작 중...")

    # JWT 시크릿 — production(JOBFIT_ENV)에서 SECRET_KEY 누락 시 여기서 실패
    try:
        from src.api.auth import get_secret
        get_secret()
    except RuntimeError as e:
        logger.error(str(e))
        raise

    # GNN 모델 로드
    from src.api.deps import model_store
    model_store.load()

    # Real Pool 빌드 — 한국 실공고 추천용 (있으면)
    from src.api.real_pool import real_pool_store
    if model_store.ready and model_store.skill_embeddings is not None:
        try:
            from src.phase1.skill_normalizer import SkillNormalizer
            normalizer = SkillNormalizer.load()
        except Exception as e:
            logger.warning(f"SkillNormalizer 로드 실패 (real_pool): {e}")
            normalizer = None
        skill_to_idx = (model_store.node_id_map or {}).get("skill", {})
        real_pool_store.build(
            skill_embeddings_trained=model_store.skill_embeddings,
            skill_to_idx=skill_to_idx,
            normalizer=normalizer,
        )

    # PostgreSQL 테이블 생성 (개발용 auto-create)
    try:
        from src.api.deps import get_pg_engine
        from src.api.models.user import Base, UserSkillPresetORM  # noqa: F401 — 메타데이터 등록
        engine = get_pg_engine()
        Base.metadata.create_all(engine)
        logger.info("PostgreSQL 테이블 준비 완료")
    except Exception as e:
        logger.warning(f"PostgreSQL 연결 실패 (인증 기능 비활성화): {e}")

    # APScheduler — pytrends 일 1회 배치
    scheduler = BackgroundScheduler()
    try:
        from src.api.deps import get_neo4j_driver
        from src.scheduler.trends import run_trends_batch
        neo4j_driver = get_neo4j_driver()

        scheduler.add_job(
            run_trends_batch,
            "cron",
            hour=3,
            minute=0,
            args=[neo4j_driver],
            id="trends_batch",
        )
        scheduler.start()
        logger.info("pytrends 배치 스케줄러 시작 (매일 03:00)")
        app.state.scheduler = scheduler
    except Exception as e:
        logger.warning(f"스케줄러 시작 실패: {e}")

    logger.info("JobFit API 준비 완료")
    yield

    # ── 종료 시 ─────────────────────────────────────────────────────────
    if hasattr(app.state, "scheduler"):
        app.state.scheduler.shutdown()
    logger.info("JobFit API 종료")


app = FastAPI(
    title="JobFit API",
    version="0.1.0",
    description="스킬 기반 채용 공고 매칭 · Gap Analysis · AI 커리어 로드맵",
    lifespan=lifespan,
)

_origins = _cors_allow_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
if _origins == ["*"]:
    logger.warning("CORS: allow_origins=* (CORS_ORIGINS 설정으로 출처를 제한하는 것을 권장합니다)")


@app.exception_handler(OperationalError)
async def _pg_operational_error_handler(request, exc: OperationalError):
    """연결 거부 등 DB 일시 불가 — 로그인/회원가입이 500으로만 보이지 않도록 503 + 안내."""
    logger.error("PostgreSQL OperationalError: %s", exc)
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "PostgreSQL에 연결할 수 없습니다. "
                "DB가 실행 중인지 확인하고(예: docker compose up -d postgres), "
                "필요하면 .env의 POSTGRES_URL을 맞춰 주세요."
            )
        },
    )


# ── 라우터 등록 ──────────────────────────────────────────────────────────────
from src.api.routers.auth import router as auth_router
from src.api.routers.skills import router as skills_router
from src.api.routers.jobs import router as jobs_router
from src.api.routers.roadmap import router as roadmap_router
from src.api.routers.trends import router as trends_router
from src.api.routers.company import router as company_router
from src.api.routers.competitor import router as competitor_router
from src.api.routers.explain import router as explain_router

app.include_router(auth_router)
app.include_router(skills_router)
app.include_router(jobs_router)
app.include_router(roadmap_router)
app.include_router(trends_router)
app.include_router(company_router)
app.include_router(competitor_router)
app.include_router(explain_router)


@app.get("/health")
def health():
    from src.api.deps import model_store
    from src.api.real_pool import real_pool_store

    meta = model_store.meta
    return {
        "status": "ok",
        "gnn_ready": model_store.ready,
        "skills": len(model_store.canonical_skills or []),
        "model_meta": {
            "version":  meta.version  if meta else None,
            "trained":  meta.trained  if meta else None,
            "n_skills": meta.n_skills if meta else None,
            "n_jobs":   meta.n_jobs   if meta else None,
            "sources":  meta.sources  if meta else [],
            "issues":   model_store.meta_issues,
        },
        "real_pool": {
            "ready": real_pool_store.ready,
            "size":  len(real_pool_store.jobs),
        },
    }
