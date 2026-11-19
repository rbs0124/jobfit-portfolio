"""PostgreSQL User 테이블 + Pydantic 스키마"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, DateTime, Text
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class UserORM(Base):
    __tablename__ = "users"

    user_id  = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email    = Column(String, unique=True, nullable=False, index=True)
    hashed_pw = Column(String, nullable=False)
    name     = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class UserSkillPresetORM(Base):
    """사용자별 스킬 목록 프리셋 (빠른 입력용)"""
    __tablename__ = "user_skill_presets"

    preset_id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    skills = Column(Text, nullable=False)  # JSON 배열 문자열
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


# ── Pydantic 스키마 ──────────────────────────────────────────────────────────
from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)   # 2026-11-20: 최소 길이 없던 문제 (로그인은 기존 계정 때문에 제한 없음)
    name: str
    skills: list[str] = []  # 초기 보유 스킬
    # Neo4j User.target_category — 동일 직군 사용자 풀 비교용
    target_category: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str


class UserProfile(BaseModel):
    user_id: str
    email: str
    name: str
    skills: list[str] = []
    target_category: str | None = None


class MeUpdateRequest(BaseModel):
    name: str | None = None
    target_category: str | None = None
    skills: list[str] | None = None


class SkillPresetCreate(BaseModel):
    name: str
    skills: list[str]


class SkillPresetOut(BaseModel):
    preset_id: str
    name: str
    skills: list[str]
    created_at: str | None = None
