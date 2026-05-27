"""JWT 인증 유틸리티"""

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

logger = logging.getLogger(__name__)

_DEV_PLACEHOLDER = "changeme-very-long-secret-key-here"


def get_secret() -> str:
    """
    SECRET_KEY는 .env에 설정 권장.
    미설정 + JOBFIT_ENV=production 이면 기동 거부.
    그 외(로컬 개발)에는 insecure placeholder + 경고 로그.
    """
    key = (os.getenv("SECRET_KEY") or "").strip()
    if key:
        return key
    env = (os.getenv("JOBFIT_ENV") or "development").lower().strip()
    if env in ("production", "prod"):
        raise RuntimeError(
            "SECRET_KEY 환경 변수를 설정하세요. production 배포에서는 기본값을 사용할 수 없습니다."
        )
    logger.warning(
        "SECRET_KEY 미설정 — 개발용 기본 키 사용 중입니다. "
        "배포 전에 .env에 SECRET_KEY를 설정하고 JOBFIT_ENV=production 을 권장합니다."
    )
    return _DEV_PLACEHOLDER


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(user_id: str, email: str, expires_minutes: int = 60) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    payload = {"sub": user_id, "email": email, "exp": expire}
    return jwt.encode(payload, get_secret(), algorithm="HS256")


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, get_secret(), algorithms=["HS256"])
    except JWTError:
        return None
